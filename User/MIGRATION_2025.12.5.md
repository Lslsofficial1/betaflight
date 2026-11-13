# Betaflight 2025.12.5 自定义分支与 HAJIMI F405 构建

更新日期：2026-10-30。本次目标：STM32F405 + 用户确认的 **ICM45686**。

## 1. 正确打开工作树

开发目录是 `/home/lan/src/betaflight-2025.12.5`，分支为
`bf-2025.12.5-custom`。它已经基于官方标签 `2025.12.5`
（`7348054f268f0058574719c134e9f149565bb8ea`）重新移植两个自定义提交。

`already checked out at ...` 是 Git 防止同一分支同时用于两个工作树的正常保护。
不要在旧 `/home/lan/src/betaflight` 目录强制签出此分支；在 VS Code 中打开新目录：

```bash
code -n /home/lan/src/betaflight-2025.12.5
```

也可以打开根目录的 `betaflight-2025.12.5.code-workspace`。旧目录仍在 `dev`，
没有改动其源码或未跟踪的文件。旧 `bf-4.5.2-custom` 分支保留；另外创建了
`backup/bf-2025.12.5-before-port-20261030`，保存迁移前的
`c00cb6c4f3c0fa930ed179754335624fa180391a`。

新配置和本次后续适配保留为工作区改动，没有自动推送到远程。

## 2. 配置区别

| CONFIG | IMU | 用途 |
| --- | --- | --- |
| `HAJIMI_F405_45686` | ICM45686 | 本次新增、推荐的配置名 |
| `HAJIMI_F405_45688` | ICM45686 | 旧目录名的兼容入口，包含上述配置，不代表另一颗芯片 |
| `HAJIMI_F405_PRO` | ICM42688P | 原配置保留，内容未修改 |
| `Microair_H743_BMI088` | BMI088 | 随分支移植并完成软件回归，历史实板记录仍是 4.5.2 |

ICM45686 使用官方 `USE_ACCGYRO_ICM45686` 驱动，不再定义 ICM42688P 宏。
保留原 PCB 的 SPI1 PA5/PA6/PA7、CS PA4、DRDY PC4、CW270 安装方向和 8 MHz
晶振配置。用户没有提供新接线表，因此这些是沿用值，不是本次实板确认的结果。
除 IMU、旧 CLKIN 输出和 PID 默认分频外，其他外设接线沿用原配置。

禁用原 ICM42688P 的 `USE_GYRO_CLKIN`、PB15 CLKIN 定义和对应定时器映射，
ICM45686 使用内部时钟。官方驱动目标陀螺仪 ODR 为 6.4 kHz；本配置的
`DEFAULT_PID_PROCESS_DENOM = 2`，默认 PID 为约 3.2 kHz。实际频率和 CPU 余量
仍需实板测量。保留旧参数刷写时，新默认值不会强制覆盖旧分频设置。

## 3. 编译链和编译命令

使用 ARM GCC **13.3.1**。本机重用已经安装的工具链：

```text
/home/lan/src/betaflight/tools/arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi
```

新目录 `mk/local.mk` 固定了这个前缀；不要删除旧目录下共享的工具链安装。
`mk/tools.mk` 已改为检查实际 `ARM_SDK_PREFIX` 对应的 GCC，而不是 PATH 中可能
残留的 10.3.1。没有修改要求版本，也没有用覆盖版本号的方式跳过校验。

在新工作树中执行：

```bash
make -j4 CONFIG=HAJIMI_F405_45686 CONFIG_DIR=User CCACHE= \
  obj/betaflight_2025.12.5_STM32F405_HAJIMI_F405_45686.hex
```

`-j4` 表示最多四个并行任务；`CONFIG` 是配置目录名；`CONFIG_DIR=User` 表示从
`User/configs/` 读取板级文件；`CCACHE=` 不使用 ccache；最后一项直接指定 HEX
产物，避免默认目标递归构建时改变并行度。

其他电脑可以通过 `ARM_SDK_PREFIX=/实际工具链/bin/arm-none-eabi-` 指定自己的
13.3.1 安装，或重新运行环境脚本。源码中的 `mk/local.mk` 被 Git 忽略，不作为
其他机器的通用安装路径。

本次 HEX 的 SHA-256（重新构建可能因构建时间改变）：

```text
36df18f0be3a053e24890c8b6b140d9b34752d84b2bc8576868d606472dac2af
```

## 4. VS Code / clangd

新工作树已生成 456 个 C/C++ 编译单元的 `compile_commands.json`，使用真实的
GCC 13.3.1 和新平台目录，不是复制旧编译数据库。

```bash
python3 fast_set_up/setup_betaflight.py \
  --toolchain-path /home/lan/src/betaflight/tools/arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi \
  --clangd-path /home/lan/src/betaflight/tools/clangd_18.1.3/bin/clangd \
  --board-name HAJIMI_F405_45686 --config-root User --jobs 4 --force
```

`--force` 在替换现有生成文件前建立 `.bak` 备份，不修改固件源码。打开新目录后，
在 WSL 扩展环境中启用 clangd 插件，执行 `clangd: Restart language server`。
`Ctrl+Shift+B` 使用新的目标构建；刷新索引任务只重新生成编译数据库。

通用 Windows/Linux 参数解释见 `fast_set_up/SETUP.md`。其中 10.3.1 的示例针对
旧 4.5.2；当前分支的要求必须以 `mk/tools.mk` 为准。

## 5. 已完成的软件验证

- 新 HAJIMI / ICM45686、原 HAJIMI / ICM42688P、Microair / BMI088 三个目标均
  使用 GCC 13.3.1 编译成功。新 HAJIMI 的主固件区占 50.01%，RAM 占 66.11%。
- 最终 ELF 包含 ICM456xx 检测和读数函数；ICM456xx 生产驱动保持官方标签原样。
- 实际 ARM 编译参数下通过 5 个必需宏、4 个禁止宏和 11 项版本/引脚/默认分频
  编译断言，确认没有误选回 ICM42688P，也没有启用旧 CLKIN。
- 故意指定 GCC 10.3.1 时，构建检查按预期拒绝；13.3.1 能在旧 PATH 环境下构建。
- 77 项 C/C++ 回归测试通过：BMI088/ICM456xx 采样率 23、原陀螺仪 5、方向 13、
  调度器 16、DPS310 11、QMC5883L 9。安装方向和磁力计测试已适配新版接口。
- 调度器跨回绕测试还暴露重新初始化沿用旧测量窗口的问题，现已在初始化时重置
  频率/相位跟踪状态；15 秒、480 MHz、2 kHz 的实际调度器模拟通过。
- 环境脚本 40 项测试通过；clangd 18.1.3 检查 ICM456xx 源码为 0 错误，LSP
  检查未激活区域支持和翻译单元诊断均通过。

重跑 C/C++ 测试（在源码根目录）：

```bash
make -C src/test -j4 \
  test_accgyro_bmi088_unittest test_sensor_gyro_unittest \
  test_alignsensor_unittest test_scheduler_unittest \
  test_baro_dps310_unittest test_compass_qmc5883l_unittest \
  CC=clang CXX=clang++ LDFLAGS=-Wl,-T,unit/pg.ld \
  OBJECT_DIR=../../obj/test-migration-20261030-final
```

## 6. 尚未验证

本次未连接飞控串口、刷写、启动电机或试飞。软件验证不能确认新 PCB 的安装方向、
DRDY 电气连接、实际 ODR/丢样率、供电、减振或整机 PID 是否合适。
刷写前拆桨并备份配置；不要把 4.5.2 的完整 dump 原样导入新版，也不要用完整擦除
代替逐项配置检查。烧写后的识别、校准、方向、资源、实际任务频率和接管/失控保护
必须另行验证。原 BMI088 4.5.2 的实板验证不能视为本版本已经飞行验证。
