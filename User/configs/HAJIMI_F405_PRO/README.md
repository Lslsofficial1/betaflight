# HAJIMI_F405_PRO：Betaflight 4.5.2 + 磁力计自动识别

本次固件使用官方 `4.5.2` 标签对应的源码
`024f8e13d4e642eb6a380308685b9ea3aa3ef1a2`，搭配本目录的 `config.h`。
源码单独导出到 `obj/hajimi-mag-auto-4.5.2/source/`；只额外允许板级配置覆盖
IST8310 驱动的默认地址，当前工作分支的其他定制修改没有带入本固件。
默认型号使用 4.5.2 原有的 `AUTO`，不限制为某一种磁力计。

BE-182i 已经由用户确认使用 400 kHz、地址 14 和 IST8310 可以正常连接。
为了同时支持其他型号，本次默认使用：

| CLI 设置 | 固件配置 |
| --- | --- |
| `i2c1_clockspeed_khz = 400` | `I2C1_CLOCKSPEED 400` |
| `mag_i2c_address = 0` | `MAG_I2C_ADDRESS 0`，每个驱动使用自己的默认地址 |
| `mag_hardware = AUTO` | 4.5.2 原有的 `MAG_DEFAULT` |
| IST8310 自动探测地址为 `0x0E` | `IST8310_MAG_I2C_ADDRESS 0x0E` |

例如 HMC5883 使用 `0x1E`、QMC5883 使用 `0x0D`，本板的 IST8310 使用 `0x0E`。
其他板型没有定义 `IST8310_MAG_I2C_ADDRESS` 时，保持 4.5.2 原驱动的 `0x0C` 默认地址。
`AUTO` 只尝试已编译的驱动和各驱动默认地址，不扫描全部 I2C 地址，也不保证支持所有型号。

## 固件与验证

在仓库根目录下，本次产物为：

- `obj/hajimi-mag-auto-4.5.2/betaflight_4.5.2_STM32F405_HAJIMI_F405_PRO_MAG_AUTO.hex`：供 Configurator 加载本地固件。
- 同名 `.bin`：从 `0x08000000` 开始的二进制镜像。
- `obj/hajimi-mag-auto-4.5.2/main/betaflight_STM32F405_HAJIMI_F405_PRO.elf`：链接产物。
- `obj/hajimi-mag-auto-4.5.2/build.log`：完整构建日志。
- `obj/hajimi-mag-auto-4.5.2/verification.txt`：验证结果。
- `obj/hajimi-mag-auto-4.5.2/mag-auto.patch`：相对官方 4.5.2 的源码补丁。
- `obj/hajimi-mag-auto-4.5.2/SHA256SUMS`：HEX、BIN、ELF、配置快照和源码补丁的 SHA-256。

使用 xPack ARM GCC 10.3.1 完成编译，无编译警告或错误。
FLASH1 使用 492107 / 1015808 字节（48.44%），RAM 使用 87360 / 131072 字节
（66.65%），CCM 使用 15152 / 65536 字节（23.12%）。
已检查最终宏定义、链接后的 HMC5883/QMC5883/IST8310 驱动、I2C1 中断处理、
固件中实际的 I2C1 默认配置、罗盘默认设置函数的反汇编、HEX 校验和及 HEX/BIN 内容一致性。
实际 IST8310 驱动通过了默认地址覆盖、保留用户指定地址及拒绝错误芯片 ID 的测试，
同时验证其他板型保持原驱动默认地址。新生成的固件尚未刷入实板复测。

## config.h 检查结果

| 项目 | 结果及处理 |
| --- | --- |
| 磁力计功能 | 原文件只有 `USE_MAG_IST8310`，缺少顶层 `USE_MAG`，无法启用完整磁力计功能。已补上 `USE_MAG`，保留原有驱动宏。 |
| I2C 引脚 | `I2C1_SCL_PIN = PB6`、`I2C1_SDA_PIN = PB7` 均符合 F405 的 I2C1 映射，没有与本配置的其他引脚重复。 |
| 磁力计总线 | 原有 `MAG_I2C_INSTANCE = I2CDEV_1` 正确，保留。CLI 中总线编号为 `1`。 |
| 磁力计地址与型号 | 默认 `AUTO`，全局地址 `0`；IST8310 驱动默认地址单独设为用户已验证的 `0x0E`。 |
| I2C 时钟 | 4.5.2 未指定时默认 800 kHz。已加入 `I2C1_CLOCKSPEED = 400`，符合 IST8310 的最高 400 kHz 接口规格。 |
| 气压计 | DPS310 同样使用 I2C1。磁力计与气压计可以共享这组总线，前提是各自地址不同。 |
| OSD / Flash SPI | 片选定义分别放在 SPI2 / SPI3 引脚组旁，但实例设置为 OSD→SPI3、Flash→SPI2，疑似与预期接线不符。代码分组不能证明实际布线；已按用户要求保留，需按原理图核实 SCK/MISO/MOSI。 |
| PA3 复用 | `UART2_RX_PIN` 与 `RX_PPM_PIN` 共用 PA3；不能同时使用 UART2 RX 和 PPM 输入。保持原配置。 |
| 定时器 | 映射索引均存在：电机使用 TIM3 CH4/CH3、TIM2 CH3/CH4；舵机使用 TIM8 CH4/CH3；CLKIN 使用 TIM12 CH2。 |
| 板名 / 厂商 | `HaJiMi_F405_PRO` 与 `XXXX` 可编译；`XXXX` 是占位厂商标识，不能据此认定为官方认证目标。 |

## 连接与刷入后的配置

BE-182i 的 SCL（针 5）接 PB6，SDA（针 6）接 PB7，GND（针 3）与飞控共地，
VCC（针 4）接 5 V。BE-182i/BE-252i 说明书给出的模块供电范围均为 3.6–5.5 V，推荐 5 V。
确认 SCL/SDA 有适当的外部上拉；本配置未启用 MCU 内部上拉。
此驱动不需要额外连接 DRDY 引脚来读取数据。

刷入前保存当前 `diff all`。在 Configurator 中加载上述 HEX。
**默认值在初始化或恢复默认配置时生效，刷写固件不会主动覆盖已有保存参数。**
保留旧配置刷写后，原先指定的 `IST8310`、地址 `14` 不会自动切换。
刷入本次 MAG_AUTO 固件后，可执行：

```text
set i2c1_clockspeed_khz = 400
set mag_i2c_address = 0
set mag_hardware = AUTO
save
```

这组设置依赖本次固件对 IST8310 默认地址的覆盖，不适用于之前未修改驱动地址的固件。
可执行本目录 [enable-ist8310.cli](enable-ist8310.cli) 中的命令修正这些设置，最后的 `save` 会重启。
如需验证全新默认配置，应先备份，再在 Configurator 中启用完全擦除刷入或执行恢复默认；
这会同时清除接收机、端口、电机等其他配置，需要重新配置。
如果之后恢复备份，也要再次核对磁力计设置，避免旧值覆盖。

本固件和 CLI 文件均使用 `mag_i2c_address = 0` 和 `mag_hardware = AUTO`。
IST8310 被自动探测时会使用其板级默认地址 `0x0E`；其他驱动使用各自的默认地址。
如果某个模块配置了非默认地址，可手动指定 `mag_i2c_address`：

| 模块 7 位地址 | CLI 的 mag_i2c_address 值 |
| --- | --- |
| `0x0C` | `12` |
| `0x0D` | `13` |
| `0x0E` | `14` |
| `0x0F` | `15` |

上表用于手动指定地址；平时保持 `0`，避免把所有型号都限制到同一个地址。

重启后用 `status` 检查实际识别的磁力计型号（BE-182i 应显示 `MAG=IST8310`），用 `get mag_`、
`get i2c1_clockspeed_khz` 和 `resource` 核对总线、地址、时钟和引脚。
退出 CLI 后在 Configurator 的传感器页面查看磁力计三轴曲线，转动模块确认数值更新，
再进行磁力计校准，并按安装方向调整 `align_mag`。
自行读取数据时，4.5.2 的 `MSP_RAW_IMU` 响应中最后三个 int16 值为磁力计 X/Y/Z
（已应用固件的缩放、方向变换和校准，不是原始寄存器字节）。

## 重新编译本次配置快照

在仓库根目录执行以下命令。这里使用本次保留的 4.5.2 源码和配置快照。
如果要编译后来修改的 `config.h`，先更新 `CONFIG_DIR` 下的配置快照。

```bash
HAJIMI_BUILD_DIR="$PWD/obj/hajimi-mag-auto-4.5.2"
HAJIMI_ARM_PREFIX="$HOME/opt/toolchains/xpack-arm-none-eabi-gcc-10.3.1-2.3/bin/arm-none-eabi-"
make -C "$HAJIMI_BUILD_DIR/source" -j4 \
  CONFIG=HAJIMI_F405_PRO CONFIG_DIR="$HAJIMI_BUILD_DIR/config" \
  ARM_SDK_PREFIX="$HAJIMI_ARM_PREFIX" CCACHE= REVISION=024f8e13d4 \
  OBJECT_DIR="$HAJIMI_BUILD_DIR/main" BIN_DIR="$HAJIMI_BUILD_DIR" \
  TARGET_FULLNAME=betaflight_4.5.2_STM32F405_HAJIMI_F405_PRO_MAG_AUTO \
  "$HAJIMI_BUILD_DIR/betaflight_4.5.2_STM32F405_HAJIMI_F405_PRO_MAG_AUTO.hex" \
  "$HAJIMI_BUILD_DIR/betaflight_4.5.2_STM32F405_HAJIMI_F405_PRO_MAG_AUTO.bin"
```

来源：[Betaflight 4.5.2 发布记录](https://github.com/betaflight/betaflight/releases/tag/4.5.2)、
[iSentek IST8310 数据手册，版本 1.2，第 4、6、7 页](https://datasheet.lcsc.com/datasheet/pdf/bb2cac5612aa16ed0d409b965b5d784f.pdf?productCode=C2683055)。
