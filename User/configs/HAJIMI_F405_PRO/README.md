# HAJIMI_F405_PRO：2025.12.5 磁力计配置

本配置启用磁力计并默认使用 AUTO，不固定为 IST8310。
构建使用当前 2025.12.5 自定义仓库及 ARM GCC 13.3.1。

| 设置 | 默认值 |
| --- | --- |
| 磁力计功能 | `USE_MAG`、`USE_MAG_IST8310` |
| 总线 | I2C1 |
| SCL / SDA | PB6 / PB7 |
| I2C1 时钟 | 400 kHz |
| `mag_hardware` | AUTO |
| `mag_i2c_address` | 0，各驱动使用自身默认地址 |
| IST8310 驱动默认地址 | `0x0E`，即十进制 14 |

本版本的 IST8310 驱动已经使用 `0x0E`，无需移植 4.5.2 的驱动补丁。
`USE_MAG` 会包含本版本支持的磁力计驱动；例如 HMC5883 使用 `0x1E`，
QMC5883 使用 `0x0D`。AUTO 不扫描全部 I2C 地址，不支持的型号仍无法识别。
使用非标准地址的模块时，可用 `mag_i2c_address` 显式指定其 7 位地址。

BE-182i 的 VCC（针 4）接 5 V、GND（针 3）共地、SCL（针 5）接 PB6、
SDA（针 6）接 PB7。供电范围按模块说明书为 3.6–5.5 V，推荐 5 V。

## 固件和验证记录

- HEX：`obj/hajimi-mag-auto-2025.12.5/betaflight_2025.12.5_STM32F405_HAJIMI_F405_PRO_MAG_AUTO.hex`
- BIN：上述文件的同名 `.bin`。
- ELF：`obj/hajimi-mag-auto-2025.12.5/main/betaflight_STM32F405_HAJIMI_F405_PRO.elf`
- 完整日志、校验结果、配置快照和 SHA-256 清单位于相同构建目录。

本次构建只验证软件和固件产物，尚未刷入实板验证或试飞。

## 刷入后的已有配置

默认值在初始化或恢复默认配置时生效；保留已有参数刷写不会自动覆盖它们。
刷入本版后，可使用 [enable-mag-auto.cli](enable-mag-auto.cli) 更新这组设置。
最后的 `save` 会保存并重启。

重启后使用 `status` 确认识别结果，BE-182i 应显示 `MAG=IST8310`；
使用 `get mag_`、`get i2c1_clockspeed_khz` 和 `resource` 核对配置。
传感器页面确认三轴数据更新后，再按实际安装方向进行磁力计校准。

## 重新编译

在本仓库根目录执行，产物使用独立目录，不覆盖原来的 HEX：

```bash
HAJIMI_BUILD_DIR="$PWD/obj/hajimi-mag-auto-2025.12.5"
mkdir -p "$HAJIMI_BUILD_DIR"
make -j4 CONFIG=HAJIMI_F405_PRO CONFIG_DIR=User CCACHE= \
  ARM_SDK_PREFIX=/home/lan/src/betaflight/tools/arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi/bin/arm-none-eabi- \
  OBJECT_DIR="$HAJIMI_BUILD_DIR/main" BIN_DIR="$HAJIMI_BUILD_DIR" \
  TARGET_FULLNAME=betaflight_2025.12.5_STM32F405_HAJIMI_F405_PRO_MAG_AUTO \
  "$HAJIMI_BUILD_DIR/betaflight_2025.12.5_STM32F405_HAJIMI_F405_PRO_MAG_AUTO.hex" \
  "$HAJIMI_BUILD_DIR/betaflight_2025.12.5_STM32F405_HAJIMI_F405_PRO_MAG_AUTO.bin"
```

工具链由当前仓库的 `mk/local.mk` 固定为共享的 GCC 13.3.1 安装。
