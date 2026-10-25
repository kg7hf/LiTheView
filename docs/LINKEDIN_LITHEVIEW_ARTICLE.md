# Bringing my embedded C++ graphics library into VS Code

I originally developed LiTheView in the early 2010s. Recently, I returned to it with a
question: could the familiar experience of designing MFC forms work well for modern
embedded C++, while keeping the application in charge of its hardware and resources?

The refreshed project is now public, with a C++23 graphics library, a VS Code form
designer, and examples that run on Windows and STM32 hardware.

**Explore the project: [LiTheView on GitHub](https://github.com/kg7hf/LiTheView).**

![LiTheView designer in VS Code with the H750 application running in Windows](https://raw.githubusercontent.com/kg7hf/LiTheView/main/docs/images/designer-and-windows-simulator.png)

*The board in the foreground is a Windows simulator using a photograph of the hardware.
The form behind it is open in the VS Code designer.*

## A familiar way to build embedded interfaces

If you have used MFC or a C# visual designer, the workflow should feel familiar:
place controls on a form, set their properties, generate the UI code, and connect named
event handlers to your application.

The embedded constraints remain explicit. Display dimensions, native pixel format,
input devices and available memory all influence the design.

LiTheView becomes a dependency inside your application, perhaps under
`Middlewares/Third_Party/LiTheView`, `externals`, or your own UI directory. Your application
remains the main project. The designer supplements VS Code; CMake builds the application
and your debugger runs it. Handwritten handlers stay separate from generated files.

## Develop the application before the hardware arrives

The Windows simulator and embedded target share application logic and generated UI.
The platform layer supplies the display and input implementations.

A mouse click can represent a touchscreen contact. A clickable region on a device
photograph can represent a physical push-button. On the board, actual device drivers
supply those events to the same application code.

The H750 starter also runs FreeRTOS on Windows, exercising the shared application task
structure. That makes the simulator useful for developing and debugging behavior before
the hardware is ready. Physical display timing, wiring and device behavior still need
verification on the board.

## Match the display you are building for

The graphics configuration selects native rendering formats such as RGB565, XRGB8888
or packed low-bit-depth storage. A constrained display does not need a large RGB staging
framebuffer followed by conversion on every update.

Display compatibility and target resource budgets are separate checks. You can define
and exercise a UI before choosing its MCU, then evaluate the target's memory and transfer
constraints when integrating the hardware.

The core has no STM32 HAL or FreeRTOS dependency. Those belong to the application, just
as its sensors, motor controllers and communication interfaces do.

## Built through practical use cases

I am developing the refreshed library through real workflows: start with a blank display,
add controls, connect handlers, run the Windows build, and then run the embedded build.
Each step helps expose what the library and designer need to make the next step clear.

LiTheView is still evolving, and is available under GPLv3. If you build embedded control
panels, I would welcome feedback on the architecture, designer and getting-started experience.

**[Visit the LiTheView repository](https://github.com/kg7hf/LiTheView)** for the code,
screenshot and examples, or start with the
**[build environment guide](https://github.com/kg7hf/LiTheView/blob/main/docs/BUILD_ENVIRONMENT.md)**.

What is the biggest obstacle you encounter when moving an embedded UI from desktop
simulation to real hardware?
