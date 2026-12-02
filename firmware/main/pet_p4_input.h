/*
 * [Input] Physical-input runtime lifecycle and desktop input-config commands.
 * [Output] Version-10 P4 input configuration API with editable joystick navigation
 *          plus a coherent bounded-try joystick ADC diagnostic snapshot.
 * [Pos] Public interface for the ESP32-P4 input runtime.
 * [Sync] If this file changes, update `firmware/.folder.md` and `protocol.md`.
 */

#pragma once

#include <stdbool.h>

#include "cJSON.h"
#include "esp_err.h"
#include "pet_p4_protocol.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PET_P4_INPUT_CONFIG_VERSION 10
#define PET_P4_INPUT_MAX_BINDINGS 19
#define PET_P4_INPUT_EVENT_MAX 40
#define PET_P4_INPUT_ACTION_MAX 24
#define PET_P4_INPUT_VALUE_MAX 160

typedef struct {
  bool ready;
  int center_x;
  int center_y;
  int current_x;
  int current_y;
  int minimum_x;
  int maximum_x;
  int minimum_y;
  int maximum_y;
} pet_p4_input_joystick_snapshot_t;

esp_err_t pet_p4_input_init(void);
esp_err_t pet_p4_input_reset_config(void);
void pet_p4_input_process(
  pet_p4_runtime_state_t *state,
  pet_p4_send_line_fn send_line,
  void *ctx
);
bool pet_p4_input_handle_config(
  const cJSON *payload,
  bool legacy_button_config,
  pet_p4_send_line_fn send_line,
  void *ctx
);
bool pet_p4_input_send_config_state(
  const cJSON *request,
  const char *board_device_id,
  pet_p4_send_line_fn send_line,
  void *ctx
);
cJSON *pet_p4_input_config_state(const cJSON *request, const char *board_device_id);
unsigned int pet_p4_input_dropped_events(void);
/* Read-only completed observation; no ADC read or input event. Unavailable
 * publication returns zeroed ready=false, never a mixed partially updated row. */
void pet_p4_input_get_joystick_snapshot(pet_p4_input_joystick_snapshot_t *snapshot);
/* On-screen Back key of YDP430 boards built with PET_P4_SOFT_BACK. Applies the
 * factory Back behaviour of the current page without reading key bindings. */
void pet_p4_input_system_back(
  pet_p4_runtime_state_t *state,
  pet_p4_send_line_fn send_line,
  void *ctx,
  unsigned long long ts_ms
);

#ifdef __cplusplus
}
#endif
