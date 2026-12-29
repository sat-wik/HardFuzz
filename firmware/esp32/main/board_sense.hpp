// board_sense.hpp — is the FPGA configured, and does the target supply VREF? Without either one
// the target's UART is cut off and every test ends in "no answer from the DUT".
#pragma once
#include "driver/gpio.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_log.h"
#include "hf_config.hpp"

namespace hf {

class BoardSense {
    adc_oneshot_unit_handle_t adc_  = nullptr;
    adc_cali_handle_t         cali_ = nullptr;       // stays null if anything here fails
public:
    BoardSense() {
        gpio_set_direction(FPGA_DONE, GPIO_MODE_INPUT);

        adc_oneshot_unit_init_cfg_t unit{};
        unit.unit_id = ADC_UNIT_1;
        adc_oneshot_chan_cfg_t chan{};
        chan.atten    = ADC_ATTEN_DB_6;              // up to about 1.75 V; 5.5 V / 4 is 1.4 V
        chan.bitwidth = ADC_BITWIDTH_DEFAULT;
        adc_cali_curve_fitting_config_t cal{};
        cal.unit_id  = unit.unit_id;
        cal.chan     = VREF_ADC;
        cal.atten    = chan.atten;
        cal.bitwidth = chan.bitwidth;
        esp_err_t err = adc_oneshot_new_unit(&unit, &adc_);
        if (err == ESP_OK) err = adc_oneshot_config_channel(adc_, VREF_ADC, &chan);
        if (err == ESP_OK) err = adc_cali_create_scheme_curve_fitting(&cal, &cali_);
        if (err != ESP_OK) ESP_LOGW("hardfuzz", "cannot measure VREF: %s", esp_err_to_name(err));
    }

    bool fpga_ready() const { return gpio_get_level(FPGA_DONE) != 0; }

    // The target's supply in mV, or -1 if it cannot be measured.
    int vref_mv() const {
        int mv = 0;
        if (!cali_ || adc_oneshot_get_calibrated_result(adc_, cali_, VREF_ADC, &mv) != ESP_OK) return -1;
        return mv * 4;                               // R33 and R34 divide by 4
    }
};

}  // namespace hf
