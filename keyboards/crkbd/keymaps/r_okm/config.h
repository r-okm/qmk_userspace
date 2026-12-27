#pragma once

#define MASTER_LEFT
// #define MASTER_RIGHT

#define DEBOUNCE 15
#define FLOW_TAP_TERM 150
#define TAPPING_TERM 200

// Constant cursor speed: with TIME_TO_MAX 0 and MOVE_DELTA 1, every step after the first is exactly the max speed
#define MOUSEKEY_TIME_TO_MAX 0
#define MOUSEKEY_MOVE_DELTA 1
// Step sizes (up to 127). keymap.c switches to the vertical one while only MS_UP / MS_DOWN is held
#define MOUSEKEY_MAX_SPEED 30
#define MOUSE_VERTICAL_SPEED 15
