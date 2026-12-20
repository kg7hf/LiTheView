// SPDX-FileCopyrightText: 2026 Paul R. Decker
// SPDX-License-Identifier: GPL-3.0-only

#include "Application/app_main.h"

#include "Application/status.hpp"
#include "Application/ui.hpp"
#include "Config/rtos_config.h"
#include "Devices/indicator.hpp"
#include "cmsis_os2.h"

// Both platform mains enter this same task. UI ownership stays on this task
// across input dispatch, navigation, and rendering on either platform.
extern "C" void appMain()
{
    if (!starter::ui::initialize())
    {
        starterAssert(__FILE__, __LINE__);
    }
    starter::status.ready.store(true, std::memory_order_release);
    const auto ticksPerHalfPeriod = osKernelGetTickFreq() / 2U;
    if (ticksPerHalfPeriod == 0U)
    {
        starterAssert(__FILE__, __LINE__);
    }
    const auto heartbeatStart = osKernelGetTickCount();
    for (;;)
    {
        if (!starter::ui::update())
        {
            starterAssert(__FILE__, __LINE__);
        }
        starter::status.heartbeats.fetch_add(1U, std::memory_order_relaxed);
        // Frame presentation takes different time on the host and the board.
        // Use elapsed RTOS ticks so both LEDs have a one-second full cycle.
        const auto elapsed = osKernelGetTickCount() - heartbeatStart;
        starter::setHeartbeat((elapsed / ticksPerHalfPeriod) % 2U != 0U);
        if (osDelay(10U) != osOK)
        {
            starterAssert(__FILE__, __LINE__);
        }
    }
}
