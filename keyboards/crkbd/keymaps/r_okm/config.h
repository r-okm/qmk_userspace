#pragma once

#define MASTER_LEFT
// #define MASTER_RIGHT

#define DEBOUNCE 15
#define FLOW_TAP_TERM 150
#define TAPPING_TERM 200

// Accelerated cursor, same values as the QMK defaults
#define MOUSEKEY_MOVE_DELTA 8
// Number of steps (about 20 ms each) to reach the max speed
#define MOUSEKEY_TIME_TO_MAX 30
// Max speeds in multiples of MOVE_DELTA. keymap.c switches to the vertical one while only MS_UP / MS_DOWN is held
#define MOUSEKEY_MAX_SPEED 10
#define MOUSE_VERTICAL_MAX_SPEED (MOUSEKEY_MAX_SPEED / 2)
