// ble_service.cpp — NimBLE GATT server for the HardFuzz campaign service.
//
// Follows ESP-IDF's examples/bluetooth/nimble/bleprph (v5.5). One phone at a time:
// advertising stops while one is connected and starts again when it leaves.
#include "ble_service.hpp"
#include "hf_config.hpp"
#include <atomic>
#include <climits>
#include <cstring>
#include <mutex>
#include <utility>
#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "os/os_mempool.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

namespace hf {
namespace {

constexpr char TAG[]  = "hardfuzz_ble";
constexpr char NAME[] = "HardFuzz";

Controller*  g_ctl = nullptr;
std::function<std::string()> g_info;
std::mutex   g_status_m;
Bytes        g_status = encode_status(ST_IDLE, 0, 0, "");     // last one sent, for a read
std::atomic<uint16_t> g_conn{BLE_HS_CONN_HANDLE_NONE};
uint16_t     g_status_h = 0;          // attribute handles, filled in by NimBLE
uint16_t     g_result_h = 0;

enum Chr : intptr_t { INFO, CAMPAIGN, CONTROL, STATUS, RESULT };

int access(struct ble_gatt_access_ctxt* ctxt, void* arg) {
    const intptr_t chr = reinterpret_cast<intptr_t>(arg);

    if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        int rc = 0;
        if (chr == INFO) {
            const std::string text = g_info();
            rc = os_mbuf_append(ctxt->om, text.data(), text.size());
        } else if (chr == STATUS) {
            std::lock_guard<std::mutex> lock(g_status_m);
            rc = os_mbuf_append(ctxt->om, g_status.data(), g_status.size());
        }
        return rc == 0 ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    if (ctxt->op != BLE_GATT_ACCESS_OP_WRITE_CHR) return BLE_ATT_ERR_UNLIKELY;

    static uint8_t buf[BLE_ATT_ATTR_MAX_LEN];      // only this task uses it
    uint16_t n = 0;
    if (ble_hs_mbuf_to_flat(ctxt->om, buf, sizeof buf, &n) != 0) return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
    const Reply r = chr == CAMPAIGN ? g_ctl->write_campaign(buf, n) : g_ctl->write_control(buf, n);
    if (chr == CAMPAIGN && n == 1)                 // parsing is what needs the most of both
        ESP_LOGI(TAG, "campaign received; lowest so far: %u bytes of stack, %u of heap",
                 (unsigned)uxTaskGetStackHighWaterMark(nullptr), (unsigned)esp_get_minimum_free_heap_size());
    if (r != Reply::Ok) ESP_LOGW(TAG, "refused a write, reason %d", (int)r);
    return att_error(r);
}

// Runs in the NimBLE host task, for every read and write. NimBLE is C: no exception may leave.
int access_cb(uint16_t, uint16_t, struct ble_gatt_access_ctxt* ctxt, void* arg) {
    try {
        return access(ctxt, arg);
    } catch (...) {                                // out of memory
        return BLE_ATT_ERR_INSUFFICIENT_RES;
    }
}

ble_gatt_chr_def characteristic(const ble_uuid128_t& uuid, Chr which, ble_gatt_chr_flags flags,
                                uint16_t* handle = nullptr) {
    ble_gatt_chr_def c{};
    c.uuid       = &uuid.u;
    c.access_cb  = access_cb;
    c.arg        = reinterpret_cast<void*>(which);
    c.flags      = flags;
    c.val_handle = handle;
    return c;
}

// Free blocks in the pool that notifications and the answers to writes both come from.
int free_buffers() {
    os_mempool_info info;
    for (os_mempool* p = nullptr; (p = os_mempool_info_get_next(p, &info));)
        if (std::strcmp(info.omi_name, "msys_1") == 0) return info.omi_num_free;
    return INT_MAX;
}

// Send one notification. It takes two buffers, and they run out while the radio link is bad.
// Wait then: a lost Result would be missing from the phone's report. The injector is disarmed
// meanwhile, and a link that is really gone ends in a disconnect long before 30 s. Leave four
// buffers free, because without one NimBLE refuses the phone's next write, which may be STOP.
void notify(uint16_t handle, const Bytes& p) {
    int rc = BLE_HS_ENOMEM;
    for (int i = 0; i < 1500 && rc == BLE_HS_ENOMEM; ++i) {
        if (i) vTaskDelay(pdMS_TO_TICKS(20));
        const uint16_t conn = g_conn;
        if (conn == BLE_HS_CONN_HANDLE_NONE) return;
        if (free_buffers() < 6) continue;
        os_mbuf* om = ble_hs_mbuf_from_flat(p.data(), p.size());
        if (om) rc = ble_gatts_notify_custom(conn, handle, om);      // frees om in every case
    }
    if (rc != 0) ESP_LOGE(TAG, "notification lost, rc=%d", rc);
}

// ---- advertising and connections ----

uint8_t g_addr_type = 0;

int gap_event(struct ble_gap_event* ev, void*);

// The app looks for the service UUID, so that goes into the advertisement itself (21 of 31
// bytes). The name goes into the scan response.
void advertise() {
    ble_hs_adv_fields adv{};
    adv.flags                = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    adv.uuids128             = &SVC_UUID;
    adv.num_uuids128         = 1;
    adv.uuids128_is_complete = 1;
    int rc = ble_gap_adv_set_fields(&adv);

    ble_hs_adv_fields rsp{};
    rsp.name             = reinterpret_cast<const uint8_t*>(NAME);
    rsp.name_len         = std::strlen(NAME);
    rsp.name_is_complete = 1;
    if (rc == 0) rc = ble_gap_adv_rsp_set_fields(&rsp);

    ble_gap_adv_params params{};
    params.conn_mode = BLE_GAP_CONN_MODE_UND;
    params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    if (rc == 0) rc = ble_gap_adv_start(g_addr_type, nullptr, BLE_HS_FOREVER, &params, gap_event, nullptr);
    if (rc != 0) ESP_LOGE(TAG, "cannot advertise, rc=%d", rc);
    else         ESP_LOGI(TAG, "advertising as \"%s\"", NAME);
}

int gap_event(struct ble_gap_event* ev, void*) {
    switch (ev->type) {
    case BLE_GAP_EVENT_CONNECT:
        ESP_LOGI(TAG, "connect, status=%d", ev->connect.status);
        if (ev->connect.status != 0) { advertise(); break; }
        g_conn = ev->connect.conn_handle;
        gpio_set_level(BLE_LED, 1);
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        ESP_LOGI(TAG, "disconnect, reason=%d", ev->disconnect.reason);
        g_conn = BLE_HS_CONN_HANDLE_NONE;
        gpio_set_level(BLE_LED, 0);
        g_ctl->disconnected();
        advertise();
        break;
    case BLE_GAP_EVENT_ADV_COMPLETE:               // NimBLE stopped advertising by itself
        advertise();
        break;
    case BLE_GAP_EVENT_MTU:
        ESP_LOGI(TAG, "mtu=%d", ev->mtu.value);
        break;
    default:
        break;
    }
    return 0;
}

void on_sync() {
    int rc = ble_hs_util_ensure_addr(0);
    if (rc == 0) rc = ble_hs_id_infer_auto(0, &g_addr_type);
    if (rc != 0) { ESP_LOGE(TAG, "no Bluetooth address, rc=%d", rc); return; }
    advertise();
}
void on_reset(int reason) { ESP_LOGE(TAG, "Bluetooth host reset, reason=%d", reason); }

void host_task(void*) {
    nimble_port_run();
    nimble_port_freertos_deinit();
}

}  // namespace

void BleServer::status(uint8_t state, std::size_t done, std::size_t total, const std::string& text) {
    const Bytes p = encode_status(state, done, total, text);
    {
        std::lock_guard<std::mutex> lock(g_status_m);
        g_status = p;
    }
    notify(g_status_h, p);
}

void BleServer::result(const hardfuzz::ScenarioResult& r) { notify(g_result_h, encode_result(r)); }

void BleServer::init(Controller& ctl, std::function<std::string()> info) {
    g_ctl  = &ctl;
    g_info = std::move(info);
    ESP_ERROR_CHECK(gpio_set_direction(BLE_LED, GPIO_MODE_OUTPUT));

    // NimBLE keeps pointers to these tables.
    static const ble_gatt_chr_def chrs[] = {
        characteristic(CHR_INFO,     INFO,     BLE_GATT_CHR_F_READ),
        characteristic(CHR_CAMPAIGN, CAMPAIGN, BLE_GATT_CHR_F_WRITE),
        characteristic(CHR_CONTROL,  CONTROL,  BLE_GATT_CHR_F_WRITE),
        characteristic(CHR_STATUS,   STATUS,   BLE_GATT_CHR_F_READ | BLE_GATT_CHR_F_NOTIFY, &g_status_h),
        characteristic(CHR_RESULT,   RESULT,   BLE_GATT_CHR_F_NOTIFY, &g_result_h),
        {},                                          // end of table
    };
    static const ble_gatt_svc_def svcs[] = {
        {BLE_GATT_SVC_TYPE_PRIMARY, &SVC_UUID.u, nullptr, chrs},
        {},
    };

    ESP_ERROR_CHECK(nimble_port_init());             // also starts the Bluetooth controller
    ble_hs_cfg.sync_cb  = on_sync;
    ble_hs_cfg.reset_cb = on_reset;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    int rc = ble_gatts_count_cfg(svcs);
    if (rc == 0) rc = ble_gatts_add_svcs(svcs);
    if (rc == 0) rc = ble_svc_gap_device_name_set(NAME);
    if (rc != 0) {
        ESP_LOGE(TAG, "cannot register the service, rc=%d", rc);
        abort();
    }
    nimble_port_freertos_init(host_task);
}

}  // namespace hf
