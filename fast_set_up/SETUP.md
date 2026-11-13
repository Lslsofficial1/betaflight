# Betaflight ARM GCC 编译与 VS Code clangd 环境配置指南

> 当前 `bf-2025.12.5-custom` 使用 GCC **13.3.1**。本指南的 10.3.1 示例针对
> 旧 4.5.2，不应覆盖当前版本要求。HAJIMI/ICM45686 的实际命令及工作树说明见
> [迁移与构建指南](../User/MIGRATION_2025.12.5.md)。

本指南面向 Windows 和 Linux 上的 **ARM Betaflight 源码开发**：准备依赖、选择固件版本和板级配置、编译固件、配置代码补全/跳转，以及可选的 SWD 烧录和调试。

本指南统一使用 **clangd 负责代码跳转、补全、语义解析和悬停提示，ARM GCC 负责实际固件编译**。
不再依赖 Microsoft C/C++ IntelliSense，也不是将固件编译器替换成 Clang。

适用于采用 GNU Make 和 `arm-none-eabi-gcc` 的源码版本，例如 4.5.x，以及仍使用这套工具链的较新版本。不同版本的工具链、目录和构建目标可能变化，**以当前检出的源码为准**。不把本脚本当作任意 STM32 工程、SITL、ESP/RP 等平台的通用构建器。

脚本只配置开发环境；不会替你确认 PCB 接线、添加缺失的传感器驱动、切换 Git 分支或烧录飞控。

## 目录

- [1. 先理解几个概念](#1-先理解几个概念)
- [2. 文件结构与脚本行为](#2-文件结构与脚本行为)
- [3. 获取源码并选择版本](#3-获取源码并选择版本)
- [4. 安装 Linux 环境](#4-安装-linux-环境)
- [Arm 官网手动下载与选包（Windows/Linux 共用）](#411-arm-官网下载与选包windowslinux-共用)
- [5. 安装 Windows 环境](#5-安装-windows-环境)
- [6. 准备板级 config.h](#6-准备板级-configh)
- [7. 运行一键配置脚本](#7-运行一键配置脚本)
- [8. 配置脚本参数详解](#8-配置脚本参数详解)
- [9. 不通过 VS Code 的命令行编译](#9-不通过-vs-code-的命令行编译)
- [10. VS Code 编译与代码跳转](#10-vs-code-编译与代码跳转)
- [11. 烧录与 SWD 调试](#11-烧录与-swd-调试)
- [12. 常见问题](#12-常见问题)
- [13. 验证脚本与参考资料](#13-验证脚本与参考资料)

## 1. 先理解几个概念

| 名称 | 具体含义 |
| --- | --- |
| VS Code | 编辑器；它本身不提供 ARM 编译器，也不决定飞控引脚 |
| GNU Make | 读取项目 Makefile，安排编译、链接和生成固件 |
| Arm 工具链 | `arm-none-eabi-gcc` 编译 C，`objcopy` 转换固件格式，`gdb` 用于调试；电脑上普通的 `gcc` 不能替代它 |
| Clang | LLVM 的 C/C++ 编译器；本指南不使用它替换固件构建中的 ARM GCC |
| clangd | 使用 Clang 解析器的语言服务器，运行在开发电脑上；读取编译数据库提供跳转、补全、诊断和悬停 |
| VS Code clangd 扩展 | 扩展 ID 为 `llvm-vs-code-extensions.vscode-clangd`；负责编辑器与 clangd 程序通信，程序和扩展都要准备 |
| `TARGET` | 源码内的平台/目标名称，例如 `STM32F405`；不一定等于芯片完整订货型号 |
| `CONFIG` | 板级配置目录名，例如 `HAJIMI_F405_PRO`；配置中的 `FC_TARGET_MCU` 决定平台 |
| `config.h` | 板子的引脚、传感器、时钟等配置；必须通过构建系统选中，文件仅放在 `User/` 不会自动生效 |
| `compile_commands.json` | 每个源文件对应的编译参数，包括 `-I` 头文件目录、`-D` 宏和 MCU 参数；供编辑器准确解析代码 |
| OpenOCD / GDB | 可选的硬件烧录、调试工具；单纯编译和代码跳转不需要 OpenOCD |

**编译配置和编辑器配置是两回事。** 修改 `.clangd` 不会改变固件；构建选错 `CONFIG`，即使代码跳转正常，也不会生成你想要的板级固件。clangd 版本不需要与 GCC 的 `10.3.1` 相同；本脚本要求 clangd 17+，以支持未激活条件编译区域的原生透明显示，建议使用适合当前操作系统的较新稳定版本。

## 2. 文件结构与脚本行为

```text
betaflight/
├── Makefile
├── mk/tools.mk                  # 当前源码要求的 GCC 版本
├── User/configs/<BOARD>/config.h # 自定义配置示例
├── fast_set_up/
│   ├── SETUP.md
│   ├── setup-betaflight.ps1      # PowerShell 入口
│   ├── setup-betaflight.sh       # Bash 入口
│   ├── setup_betaflight.py       # Windows/Linux 共用逻辑，仅使用 Python 标准库
│   └── test_setup_betaflight.py  # 自动化测试
├── compile_commands.json        # 实际 ARM GCC 编译参数，脚本生成
├── .clangd                      # clangd 专用解析调整，不改变固件构建
└── .vscode/
    ├── tasks.json               # 构建、清理当前目标、刷新代码索引
    ├── settings.json            # clangd 路径、参数；禁用重复的 C/C++ 语言服务
    ├── extensions.json          # 推荐 clangd 扩展；可选 Cortex-Debug
    └── launch.json              # 可选：OpenOCD + Cortex-Debug
```

脚本会：

1. 检查项目、GNU Make、ARM GCC、clangd 程序及板级配置；clangd 缺失或版本过旧时停止，不先禁用现有语言服务。
2. 从 `mk/tools.mk` 读取 `GCC_REQUIRED_VERSION`，与编译器 `-dumpversion` 比较，不自动绕过版本检查。
3. 向 Make 查询真实 ELF/HEX 路径，再预览 ELF 的完整编译命令，生成编译数据库和 VS Code 配置。
4. 生成明确选中该板子的默认构建任务；没有指定板子时才构建平台目标。
5. 仅在指定 OpenOCD 时生成烧录任务；同时找到 ARM GDB 时才生成调试配置。
6. 生成 `.clangd`、clangd 扩展推荐和工作区设置，使用精确的 ARM GCC/G++ 路径作为 `--query-driver` 白名单。脚本不自动安装 clangd 或 VS Code 扩展。

默认**不覆盖已有文件**。使用 `--force` / `-Force` 才允许替换，旧文件会保存为同目录下的 `文件名.时间戳.bak`。这是整文件替换，不是配置合并；已有自定义任务/设置请先检查备份。

脚本不改 `mk/local.mk`、`.gitignore` 或引脚配置，而是在任务的 Make 参数中显式传入工具链和配置目录，避免破坏本机已有设置。已有 `launch.json` 在未启用 OpenOCD 时保留，不会自动删除。

旧的 `.vscode/c_cpp_properties.json` 保留、不重写、不删除；clangd 不读取它，生成设置会关闭 Microsoft C/C++ 的 IntelliSense、补全和红线检查。旧文件存在不表示 clangd 配置失败，也不要靠修改它修复 clangd。

`--dry-run` 只执行 GCC/clangd 版本、Make 版本和 Windows shell 等前置检查，不运行 Make 配方、不初始化子模块、不写配置。它不能证明项目能够编译，或扩展已经安装/启动。`--refresh-only` 只刷新编译数据库，不检查 clangd，也不更新其设置。正常配置会执行源码自己的 Make 元数据查询和命令预览；Make 的 `$(shell ...)` 仍会执行，因此请只对可信源码运行脚本。某些新版本还可能按源码规则自动获取依赖。

## 3. 获取源码并选择版本

以下命令仅用于**新建工作目录**。如果已有工程，先用 `git status` 检查修改，不要为了切版本覆盖自己的文件。

```bash
git clone --branch 4.5.2 --depth 1 https://github.com/betaflight/betaflight.git betaflight
cd betaflight
git status --short --branch
git describe --tags --always
```

参数含义：

- `--branch 4.5.2`：选择这个标签，而不是默认开发主干。
- `--depth 1`：浅克隆，仅获取少量历史；以后查看旧历史或其他版本可能需要补充获取。
- 最后的 `betaflight`：新建的本地目录名。标签检出通常处于 detached HEAD；需要开发时可新建自己的分支。

`fast_set_up/` 是本项目附带的辅助工具，不保证官方每个标签都有。如果新检出的源码没有它，把本目录复制到新的工程根目录，或者从旧位置运行脚本并传 `--project-path`。

先检查源码的工具链要求：

```bash
# Linux / Windows 的 Bash 中
rg 'GCC_REQUIRED_VERSION' mk/tools.mk
# 未安装 rg 时：
grep GCC_REQUIRED_VERSION mk/tools.mk
```

PowerShell 中：

```powershell
Select-String -Path .\mk\tools.mk -Pattern GCC_REQUIRED_VERSION
```

例如，本项目 4.5.2 要求 **10.3.1**；其他分支可能要求 13.3.1 或别的版本。不要把“最新 GCC”当作所有固件版本的统一要求。

依赖初始化与板级配置是不同事情：

```bash
git submodule update --init --recursive
```

这里 `--init` 初始化尚未初始化的子模块，`--recursive` 包括嵌套子模块。这一步可能下载大量内容；先查看当前版本的 `.gitmodules` 和官方构建说明，缺哪个依赖再初始化哪个。没有子模块的版本不需要此步骤。板级配置可能另由 `make configs` 获取，见第 6 节。

## 4. 安装 Linux 环境

以 Debian/Ubuntu 为例，其他发行版使用自己的包管理器安装同类工具：

```bash
sudo apt update
sudo apt install build-essential git python3 curl wget tar bzip2 unzip zip
```

- `build-essential` 提供 GNU Make 和主机工具；不等于 ARM 交叉编译器。
- Python 3.8+ 用于本配置工具；不需要 `pip install`。
- `curl/wget/tar/bzip2/unzip/zip` 用于工具下载、解包或打包。
- 可选安装 `ccache` 加速重复编译；SWD 调试另装 `openocd`。

### 4.1 安装匹配的 Arm 工具链

**不必依赖 `make arm_sdk_install`。** 如果自动下载很慢，可以用浏览器或支持断点续传的下载工具，从 Arm 官网取得同一版本的预编译包，然后让配置脚本使用本地工具链。下载、解压一次即可供多个工程复用；手动安装完成后不要再执行 `make arm_sdk_install`。

#### 4.1.1 Arm 官网下载与选包（Windows/Linux 共用）

官方下载入口：

- [GNU Arm Embedded Toolchain 历史版本入口](https://developer.arm.com/additional-resources/downloads-legacy-gnu-toolchain-for-embedded-processors)：旧版 Betaflight 所需的 `10.3-2021.10`。
- [Arm GNU Toolchain 下载入口](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads)：较新工具链；仍须选择源码要求的版本，而不是直接下载最新版本。

Arm 网站可能把旧入口重定向到 [Arm 官方工具链项目](https://gitlab.arm.com/tooling/gnu-toolchains-for-arm)，并要求浏览器启用 JavaScript 或完成验证。遇到页面变化时，按发行版名称和下面的完整文件名查找；本节也提供官方文件直达链接。

选包顺序：

1. 在当前工程的 `mk/tools.mk` 中查看 `GCC_REQUIRED_VERSION`、`ARM_SDK_DIR` 和 `ARM_SDK_URL_BASE`（较新源码变量可能不同）。**本项目 Betaflight 4.5.2 要求 GCC `10.3.1`，对应工具链发行版 `10.3-2021.10`。** 发行版名称不等于 `gcc -dumpversion` 的输出。
2. 选择运行编译器的**电脑系统和 CPU 架构（Host）**。Linux 可用 `uname -m` 查看：普通 Intel/AMD 64 位电脑通常为 `x86_64`，ARM64 Linux 通常为 `aarch64`。Windows 原生编译选 Windows 包，WSL 内编译选 Linux 包。
3. 选择生成固件的**目标工具链（Target）`arm-none-eabi`**。不要选择 `arm-linux-gnueabihf`、`aarch64-none-elf` 或源码包；STM32 的 Cortex-M4/M7 不是下载包的主机架构。

当前 4.5.2 对应的预编译包：

| 编译环境 | 官网文件名与直达链接 |
| --- | --- |
| 原生 Windows，Intel/AMD x86/x64 电脑 | [gcc-arm-none-eabi-10.3-2021.10-win32.zip](https://developer.arm.com/-/media/Files/downloads/gnu-rm/10.3-2021.10/gcc-arm-none-eabi-10.3-2021.10-win32.zip) |
| Linux / WSL，x86_64 电脑 | [gcc-arm-none-eabi-10.3-2021.10-x86_64-linux.tar.bz2](https://developer.arm.com/-/media/Files/downloads/gnu-rm/10.3-2021.10/gcc-arm-none-eabi-10.3-2021.10-x86_64-linux.tar.bz2) |
| Linux，aarch64 / ARM64 电脑 | [gcc-arm-none-eabi-10.3-2021.10-aarch64-linux.tar.bz2](https://developer.arm.com/-/media/Files/downloads/gnu-rm/10.3-2021.10/gcc-arm-none-eabi-10.3-2021.10-aarch64-linux.tar.bz2) |

这里 Windows 文件名中的 `win32` 是官方包名；常规 x64 Windows 也使用这个包，不要为了寻找 `win64` 改用另一个 GCC 版本。Windows ARM64 电脑的运行兼容性需单独确认，本指南不保证该旧包可以原生运行。

以上三个文件链接于 2026-10-10 核查，最终响应为 HTTP 200。下载会重定向到 Arm 使用的 `armkeil.blob.core.windows.net` 文件存储。浏览器下载不保证网速更快，但便于使用下载管理器、续传或从网络条件更好的电脑下载后复制。保持 HTTPS 和证书校验，不用 `curl -k` 绕过校验。

如果官方发行页提供校验和或签名，请按该页说明核对下载文件。单独生成一个本地哈希并不能证明文件可信；如果只有 MD5，它只能帮助检查传输损坏，不能作为安全真实性保证。

#### 4.1.2 Linux：手动解压并接入配置脚本

以下以 `x86_64` 包为例，从工程根目录执行。先在浏览器下载文件到 `~/Downloads/`；路径不同就修改 `tar` 的文件路径。使用**尚未安装其他工具链的空目录**，不要把不同版本混合解压到同一目录：

```bash
mkdir -p tools/gcc-10.3
tar -xjf "$HOME/Downloads/gcc-arm-none-eabi-10.3-2021.10-x86_64-linux.tar.bz2" \
  -C tools/gcc-10.3 --strip-components=1
./tools/gcc-10.3/bin/arm-none-eabi-gcc -dumpversion
./tools/gcc-10.3/bin/arm-none-eabi-gcc --version
```

参数含义：

- `mkdir -p`：创建工具链目录及缺少的父目录；不会检查目录是否为空，已有目录请先查看内容。
- `tar -xjf`：`-x` 解包，`-j` 使用 bzip2 解压，`-f` 后面是下载的文件路径；Debian/Ubuntu 缺少解压程序时安装 `bzip2`。
- `-C tools/gcc-10.3`：把文件解压到此目录，而不是当前目录。
- `--strip-components=1`：移除该 Linux 包的顶层目录，让 `bin/` 直接位于 `tools/gcc-10.3/` 下；不要照搬到没有顶层目录的其他包。
- `-dumpversion`：显示用于版本比较的短版本号，这里应为 `10.3.1`；`--version` 显示完整发行信息。

如果希望在命令行下载并支持续传，可用下面的命令**替代浏览器下载**，然后让 `tar` 读取 `tools/downloads/` 中的文件：

```bash
mkdir -p tools/downloads
curl --fail --location --continue-at - \
  --output tools/downloads/gcc-arm-none-eabi-10.3-2021.10-x86_64-linux.tar.bz2 \
  https://developer.arm.com/-/media/Files/downloads/gnu-rm/10.3-2021.10/gcc-arm-none-eabi-10.3-2021.10-x86_64-linux.tar.bz2
```

`--fail` 遇到 HTTP 错误返回失败；`--location` 跟随官方重定向；`--continue-at -` 根据已有文件大小续传，没有文件时从头下载；`--output` 指定保存路径。中断后重跑同一命令即可尝试续传，不要把不同 URL 的内容续接到同一个文件。服务器或网络不支持续传时，换一个新文件名重新下载，不要直接解压残缺文件。ARM64 Linux 应将下载和解压命令中的 `x86_64` 都替换为 `aarch64`。

确认编译器能运行，并完成第 4.2 节的 clangd 安装后，把本地工具链交给脚本：

```bash
bash fast_set_up/setup-betaflight.sh \
  --toolchain-path "$PWD/tools/gcc-10.3" \
  --board-name HAJIMI_F405_PRO \
  --config-root User \
  --dry-run
```

`$PWD` 是当前工程目录；`--toolchain-path` 指定本地工具链根目录；`--board-name` / `--config-root` 选择第 6 节准备好的板级配置；`--dry-run` 只预检查，不生成文件。板名请替换为自己的配置；没有准备板级配置时，可先用 `--target-mcu STM32F405` 替代两个板级参数来检查环境。确认后去掉 `--dry-run`，已有输出文件且确定要替换时再加 `--force`。

**工具链参数指向包含 `bin/` 的根目录，不是 `bin/` 本身。** 脚本会设置构建任务的编译器 PATH 和 Make 工具前缀，不需要另写 `mk/local.mk`，也不需要运行安装目标。其他安装位置（例如 `/opt/arm/gcc-10.3`）只需修改这个参数；直接在终端手动调用 Make 时仍须设置 PATH/前缀，见第 9 节。

#### 4.1.3 可选：使用源码的自动安装目标

如果下载速度正常，也可以让当前源码自动安装：

```bash
make arm_sdk_install
```

`arm_sdk_install` 是 Makefile 提供的安装目标，不是编译固件的必要步骤。它会下载源码规定的工具链到工程的 `tools/`，需要网络、解包工具和目录写权限；慢下载、旧链接失效或需要多工程共用工具链时，使用上面的手动方式。

如果 PATH 中已经有满足要求的 `arm-none-eabi-gcc`，可以跳过下载安装，也可省略工具链参数，脚本会从 PATH 和工程 `tools/` 中查找匹配版本。发行版软件包提供的版本未必匹配旧固件；请实际运行编译器的 `-dumpversion` 检查。

### 4.2 安装 clangd 程序与 VS Code 扩展

Debian/Ubuntu、以及这些发行版的 WSL 中：

```bash
sudo apt update
sudo apt install clangd
clangd --version
command -v clangd
```

`clangd` 是开发电脑上运行的程序，不是 `arm-none-eabi-gcc` 的替代品，也不应选择 STM32 的 CPU 架构来下载它。安装后应能显示 `clangd version ...`，版本至少为 **17**。
Ubuntu 22.04 的默认软件包可能仍是 clangd 14，能做代码跳转，但会把未激活区域显示为注释色，不能只根据安装成功判断版本满足本指南。
如果发行版提供版本化命令，例如 `clangd-18`，先用它的 `--version` 检查，再给配置脚本传 `--clangd-path /usr/bin/clangd-18`，不要假设可执行文件一定叫 `/usr/bin/clangd`。
其他发行版按自己的包管理器安装，或使用 [clangd 官方安装说明](https://clangd.llvm.org/installation)中的预编译包。

若软件包版本太旧，可独立解压官方 Linux x86-64 包，不替换系统程序。下面的
18.1.3 是可复现示例，不代表最新版本；其他架构应选择对应包。

```bash
mkdir -p "$HOME/opt/clangd"
wget -c -O "$HOME/opt/clangd/clangd-linux-18.1.3.zip" \
  https://github.com/clangd/clangd/releases/download/18.1.3/clangd-linux-18.1.3.zip
unzip -n "$HOME/opt/clangd/clangd-linux-18.1.3.zip" -d "$HOME/opt/clangd"
"$HOME/opt/clangd/clangd_18.1.3/bin/clangd" --version
```

`mkdir -p` 创建缺少的目录；`wget -c` 允许续传，`-O` 指定下载文件；`unzip -n`
不覆盖已有文件，`-d` 指定解压目录。首次下载应使用新文件名，避免替换已有文件。
完整配置时传 `--clangd-path "$HOME/opt/clangd/clangd_18.1.3/bin/clangd"`，
其他配置参数照常填写；不用修改系统 PATH，也不用安装另一个 ARM GCC。

在 VS Code 扩展面板安装：

- `llvm-vs-code-extensions.vscode-clangd`：clangd，用于代码解析、补全、F12 跳转和悬停。
- `marus25.cortex-debug`：仅在需要 OpenOCD/GDB 调试时安装。

如果使用 Remote SSH / WSL，**ARM GCC、clangd 程序、配置脚本和 clangd 扩展必须处于同一个远程/Linux 环境**。
在远程窗口的扩展面板点击“安装到 WSL/SSH”，只装在 Windows 本地不够。左下角应显示正确的 WSL/SSH 连接；不能拿 Windows 的 `D:/.../clangd.exe` 配置 Linux 语言服务器。

不要同时启用 Microsoft C/C++ IntelliSense、clangd 和其他嵌入式扩展的 clangd 实例。本脚本在工作区禁用前者；其他扩展的语言服务需在此工作区停用。推荐列表只提示安装，并不自动安装扩展。

## 5. 安装 Windows 环境

Windows 原生构建仍需要 POSIX 工具，例如 `bash`、`uname`、`sed`、`awk`、`find`。**不要直接在纯 PowerShell 中调用 Makefile**；配置脚本会把构建任务交给 Git Bash / MSYS2。

准备：

1. 原生 Windows Python 3.8+，安装时启用 PATH；用 `py -3 --version` 或 `python --version` 检查。
2. VS Code 和 `llvm-vs-code-extensions.vscode-clangd` 扩展，以及可运行的 Windows clangd 程序，见第 5.5 节。
3. 与源码匹配的 **Windows 版** Arm 工具链，按下节从官网手动下载即可。
4. 提供 GNU Make 和 POSIX 工具的 Bash 环境。

### 5.1 Windows：官网 ZIP 手动安装 Arm 工具链

按第 4.1.1 节下载 `gcc-arm-none-eabi-10.3-2021.10-win32.zip`；推荐 ZIP 免安装包，方便固定版本和路径，不依赖安装程序修改系统环境变量。下载后用资源管理器、7-Zip 或 PowerShell 解压到无空格的独立目录，例如 `D:/toolchains/gcc-10.3`。盘符和路径按自己的电脑修改，目录不要混入其他版本。

PowerShell 示例，假设 ZIP 保存在当前用户的“下载”目录：

```powershell
Expand-Archive `
  -Path "$env:USERPROFILE/Downloads/gcc-arm-none-eabi-10.3-2021.10-win32.zip" `
  -DestinationPath "D:/toolchains/gcc-10.3"
Test-Path "D:/toolchains/gcc-10.3/bin/arm-none-eabi-gcc.exe"
& "D:/toolchains/gcc-10.3/bin/arm-none-eabi-gcc.exe" -dumpversion
& "D:/toolchains/gcc-10.3/bin/arm-none-eabi-gcc.exe" --version
```

- `Expand-Archive` 解压 ZIP；`-Path` 是下载文件路径，`-DestinationPath` 是解压目录。这里不使用 `-Force` 覆盖已有文件；如果“下载”目录被重定向，请使用实际文件路径。
- `Test-Path` 检查编译器是否存在，应返回 `True`。若解压工具额外生成一层目录，调整后续工具链根目录，确保根目录下直接有 `bin/`。
- `&` 是 PowerShell 调用运算符，用于执行引号里的程序路径；`-dumpversion` 应返回 `10.3.1`。

完成第 5.2 / 5.3 节的 Make、Bash 环境、第 5.5 节的 clangd 安装和第 6 节的板级配置后，从工程根目录运行：

```powershell
.\fast_set_up\setup-betaflight.ps1 `
  -ToolchainPath "D:/toolchains/gcc-10.3" `
  -ClangdPath "D:/tools/clangd/bin/clangd.exe" `
  -BashPath "C:/msys64/usr/bin/bash.exe" `
  -MakeCommand "C:/msys64/usr/bin/make.exe" `
  -BoardName "HAJIMI_F405_PRO" `
  -ConfigRoot "User" `
  -DryRun
```

`-ToolchainPath` 是包含 `bin/` 的解压根目录，不是 ZIP 路径，也不是 `bin/`；`-ClangdPath` 是 clangd **程序文件**，不是其安装根目录。`-BashPath` / `-MakeCommand` 是已安装的 Bash / Make 文件路径，下载 Arm 包不会同时安装这些工具。`-BoardName` / `-ConfigRoot` 选择板级配置，`-DryRun` 只预检查。确认后去掉 `-DryRun` 执行；已有配置需要替换时加 `-Force`，参数完整说明见第 8 节。脚本生成的构建任务会使用这个本地工具链，不必永久修改 Windows PATH，也**不必运行 `make arm_sdk_install`**。

### 5.2 推荐：使用 MSYS2 的 UCRT64 环境

安装 MSYS2 后，打开 **MSYS2 UCRT64** 终端，按官方要求更新；如果更新提示关闭终端，关闭后重新打开继续：

```bash
pacman -Syu
pacman -S --needed make git diffutils findutils gawk sed grep tar unzip zip curl
```

`-S` 安装包，`-y` 更新软件包数据库，`-u` 更新已安装包，`--needed` 跳过已是最新的包。

检查：

```bash
uname -s
make --version
git --version
```

4.5.x 的系统识别需要看到类似 `MINGW64_NT-...` 的名称；普通 MSYS 环境的 `MSYS_NT-...` 可能无法识别。配置脚本检测到 MSYS 模式时会尝试选择 `MSYSTEM=UCRT64`，仍无法识别则报错。

PowerShell 配置入口中的 `-BashPath` 可以指定 `C:/msys64/usr/bin/bash.exe`。Arm 工具链使用无空格路径，例如 `D:/toolchains/gcc-10.3`。

MSYS2 自带的普通 `gcc` 是编译 Windows 软件的，不是飞控编译器，不能替代 `arm-none-eabi-gcc`。PowerShell 包装脚本应由**原生 Windows Python**运行，不要用 MSYS 的 Python 路径混配本机 VS Code。

### 5.3 如果已经使用 Git Bash

Git Bash 通常不自带 GNU Make。确认 `make --version` 能成功；否则安装 Make，或指定 MSYS2 的 Make，例如：

```powershell
-BashPath "C:/Program Files/Git/bin/bash.exe" -MakeCommand "C:/msys64/usr/bin/make.exe"
```

这是参数片段，不是独立命令。Bash 程序本身路径可以有空格；**工程、工具链和板级配置目录不能有空格**，因为一些 Betaflight/Make 配方不支持。

在 Git Bash 中运行：

```bash
export PATH="/d/toolchains/gcc-10.3/bin:$PATH"
cd /d/projects/betaflight
arm-none-eabi-gcc -dumpversion
```

`/d/...` 是 Bash 的 D 盘写法；在 PowerShell 参数中使用 `D:/...` 或 `D:\...`，不要把两种路径语法混用。上例仅把已解压的工具链加入当前 Bash 的 PATH，关闭终端后不会永久保留。需要自动安装时，才在这个 Bash 环境单独运行 `make arm_sdk_install`。

### 5.4 Windows 使用 WSL 的另一种方式

如果选择 WSL，就按第 4 节在 WSL 内安装 **Linux 工具链**，运行 Bash 入口，并用 VS Code 的 WSL 远程窗口打开工程。建议源码放在 WSL 的 Linux 文件系统里。

clangd 程序和扩展也要安装到 WSL。原生 Windows 的 clangd 不会替代 WSL 中的程序；Windows 用户设置中已有的 `.exe` 路径会被本脚本生成的工作区 Linux 路径覆盖。

不要把 WSL 的 `bash.exe` 传给原生 Windows 脚本的 `-BashPath`。USB 飞控/调试器能否被 WSL 访问需要额外配置，不能因为编译成功就认定烧录和调试也可用。

### 5.5 Windows：安装 clangd 程序

从 [clangd 官方发布页](https://github.com/clangd/clangd/releases)选择适合开发电脑系统和架构的稳定预编译包，例如 x86_64 Windows 对应的 `clangd-windows-<版本>.zip`，不要选 Linux 包或源码包。
解压完整目录，不要只复制 `clangd.exe`：程序还需要随包提供的资源/内置头文件。也可以使用已经安装、能运行的 Windows LLVM/MSYS2 中的 clangd。

例如实际文件位于 `D:/tools/clangd/bin/clangd.exe` 时，在 PowerShell 检查：

```powershell
Test-Path "D:/tools/clangd/bin/clangd.exe"
& "D:/tools/clangd/bin/clangd.exe" --version
```

ZIP 可能包含带版本号的顶层目录，请按实际文件位置修改路径；必须输出 `clangd version ...` 且版本至少为 17。
配置时传 `-ClangdPath "D:/tools/clangd/bin/clangd.exe"`，或 Python 的 `--clangd-path`。
如果 `clangd` 已在原生 Windows PATH 中可运行，可以省略该参数。clangd 程序路径可以含空格，因为它不进入 Make 配方；ARM GCC、工程和配置根目录仍须遵守无空格限制。

然后在当前 Windows VS Code 窗口安装 clangd 扩展。安装扩展和安装可执行程序是两件事，本脚本不自动完成它们。

## 6. 准备板级 config.h

### 6.1 使用现成板级配置

配置仓库未准备好时，在符合该版本要求的 Bash 环境中运行：

```bash
make configs
```

该命令可能 clone/pull 配置仓库，或在新版本初始化配置子模块。它会访问网络、修改配置目录；已有自定义修改时先检查，不要当作纯查询命令。

**固件版本与配置格式必须匹配。** 4.5.x 使用：

```text
src/config/configs/<BOARD>/config.h
```

部分较新源码还支持：

```text
src/config/configs/<MANUFACTURER>/<BOARD>/config.h
```

较新的配置仓库不能保证直接适用于 4.5.2：可能有目录分组、宏或功能变化。需要使用对应版本兼容的配置，或把选中的板级文件审查后放到自己的平铺目录。脚本会检查分组布局是否被当前 `mk/config.mk` 支持，不会偷偷改变配置内容。

### 6.2 使用自己的 config.h

推荐结构：

```text
User/
└── configs/
    └── HAJIMI_F405_PRO/
        └── config.h
```

如果只有 `User/config.h`，先**复制**到上述位置，保留原文件。例如：

```bash
mkdir -p User/configs/HAJIMI_F405_PRO
cp -i User/config.h User/configs/HAJIMI_F405_PRO/config.h
```

`-p` 允许创建多级目录；`cp -i` 遇到已存在的目标先确认。如果配置已在正确位置，不要重复复制旧文件覆盖它。

PowerShell 对应操作：

```powershell
New-Item -ItemType Directory -Force .\User\configs\HAJIMI_F405_PRO
Copy-Item .\User\config.h .\User\configs\HAJIMI_F405_PRO\config.h -Confirm
```

关键配置示例，仅表示字段含义，不是可直接用于任意板子的完整配置：

```c
#define FC_TARGET_MCU STM32F405
#define BOARD_NAME HaJiMi_F405_PRO
#define MANUFACTURER_ID XXXX
#define SYSTEM_HSE_MHZ 8
```

- `FC_TARGET_MCU`：构建平台，需对应源码里的有效目标；脚本要求这里是直接的目标名称，不是复杂宏表达式。
- `BOARD_NAME`：固件报告的板名；它可以与目录名不同。
- `MANUFACTURER_ID`：制造商标识。
- `SYSTEM_HSE_MHZ`：板上外部晶振频率，单位 MHz，应按实际硬件填写。

构建选择的是目录名 `CONFIG=HAJIMI_F405_PRO`，不是 `BOARD_NAME=HaJiMi_F405_PRO`。

引脚、SPI 实例、片选、传感器型号、方向和电机定时器等必须按原理图核对。编译成功不等于硬件正确，也不会让源码尚未支持的器件自动工作。

## 7. 运行一键配置脚本

以下示例从工程根目录运行，路径请改成你的实际路径。先安装 ARM GCC 和 clangd 程序/扩展。默认输出会写入工程根目录的 `.vscode/`、`.clangd` 和 `compile_commands.json`，不是 `fast_set_up/`。

### 7.1 Linux：自定义飞控

先预检查：

```bash
bash fast_set_up/setup-betaflight.sh \
  --board-name HAJIMI_F405_PRO \
  --config-root User \
  --dry-run
```

确认板名、GCC、clangd 和输出目录正确后，去掉 `--dry-run` 执行。如果已有配置并且确认要替换，加 `--force`：

```bash
bash fast_set_up/setup-betaflight.sh \
  --board-name HAJIMI_F405_PRO \
  --config-root User \
  --force
```

如果使用自行解压的工具链，再加 `--toolchain-path /opt/arm/gcc-10.3`。如果编译器在 PATH 中已经匹配，不需要写这个参数。
如果 clangd 不在 PATH 中，再加 `--clangd-path /实际路径/clangd`，注意不是 `--compiler clangd`。

### 7.2 Windows：自定义飞控

PowerShell 中：

```powershell
.\fast_set_up\setup-betaflight.ps1 `
  -ProjectPath "D:/projects/betaflight" `
  -ToolchainPath "D:/toolchains/gcc-10.3" `
  -ClangdPath "D:/tools/clangd/bin/clangd.exe" `
  -BashPath "C:/msys64/usr/bin/bash.exe" `
  -BoardName "HAJIMI_F405_PRO" `
  -ConfigRoot "User" `
  -DryRun
```

PowerShell 的行末反引号是续行符，后面不能有空格。确认输出后去掉 `-DryRun`；已有配置需要替换时加 `-Force`。

如果执行策略阻止可信脚本，可以仅对此次进程使用：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\fast_set_up\setup-betaflight.ps1 -Help
```

这不是永久修改执行策略。真正配置时在 `-File` 后提供同样的参数；执行前先审查脚本。

### 7.3 仅配置 MCU 平台

```bash
bash fast_set_up/setup-betaflight.sh --target-mcu STM32F405
```

```powershell
.\fast_set_up\setup-betaflight.ps1 -TargetMCU STM32F405 -ClangdPath "D:/tools/clangd/bin/clangd.exe"
```

这用于验证平台编译环境。没有选中自己的 `CONFIG` 时，不要把平台固件当成已经应用了自定义引脚的成品。

### 7.4 直接运行公共 Python 入口

Linux：

```bash
python3 fast_set_up/setup_betaflight.py --board-name HAJIMI_F405_PRO --config-root User --dry-run
```

Windows：

```powershell
py -3 .\fast_set_up\setup_betaflight.py --board-name HAJIMI_F405_PRO --config-root User --clangd-path "D:/tools/clangd/bin/clangd.exe" --bash-path "C:/msys64/usr/bin/bash.exe" --dry-run
```

两平台使用相同的长参数。Bash 入口原样转发参数；PowerShell 将命名参数转换为同一套长参数。

### 7.5 切换到本项目 H743/BMI088 配置的示例

如果当前要查看的是新增的 `Microair_H743_BMI088`，不能继续复制 F405 示例。
在安装 clangd 后，从本项目根目录执行，例如：

```bash
bash fast_set_up/setup-betaflight.sh \
  --toolchain-path "$HOME/opt/toolchains/xpack-arm-none-eabi-gcc-10.3.1-2.3" \
  --clangd-path /usr/bin/clangd \
  --board-name Microair_H743_BMI088 \
  --config-root User \
  --force
```

本例的工具链来自此前的 xPack 安装；clangd 路径按 `command -v clangd` 的结果调整。
板级目录名、晶振、传感器和引脚仍需与实际硬件相符。本例不会烧录飞控，也不会修改传感器驱动。

## 8. 配置脚本参数详解

帮助命令：

```bash
bash fast_set_up/setup-betaflight.sh --help
```

```powershell
.\fast_set_up\setup-betaflight.ps1 -Help
Get-Help .\fast_set_up\setup-betaflight.ps1 -Examples
```

### 8.1 工程与构建参数

| Bash / Python 参数 | PowerShell 参数 | 默认值及具体含义 |
| --- | --- | --- |
| `--project-path` | `-ProjectPath` | 脚本所在 `fast_set_up/` 的上一层；必须包含 Betaflight Makefile。显式相对路径按当前终端目录解释 |
| `--toolchain-path` | `-ToolchainPath` | 无；指定包含 `bin/arm-none-eabi-gcc` 的工具链根目录；与 `--compiler` 互斥 |
| `--compiler` | `-Compiler` | 无；指定编译器文件或 PATH 命令，如 `/usr/bin/arm-none-eabi-gcc`。两个工具链参数都省略时搜索 PATH，再搜索工程 `tools/*/bin/`，选择匹配版本 |
| `--clangd-path` | `-ClangdPath` | 默认搜索 PATH 中的 `clangd`；指定本机/远程环境的 clangd 程序文件或命令，版本需 17+。不能指向 `clang`、ARM GCC 或在 Linux/WSL 中指向 Windows `.exe`；仅刷新数据库时不检查/更新此项 |
| `--target-mcu` | `-TargetMCU` | 无板配置时默认为 `STM32F405`；对应 Make `TARGET`。有板配置时从 `FC_TARGET_MCU` 读取；若同时显式给出，必须一致 |
| `--board-name` | `-BoardName` | 无；对应 Make `CONFIG`，填写配置的叶目录名，不是路径或 `BOARD_NAME` 文本 |
| `--config-root` | `-ConfigRoot` | 指定板子时默认 `src/config`；目录下面要有 `configs/`。相对路径按工程根目录解释；传 `User`，不是 `User/configs` 或具体 config.h |
| `--bash-path` | `-BashPath` | Windows 搜索 `bash.exe`；建议明确指定 Git Bash/MSYS2 文件。Linux 不使用；不能指向 WSL bash。旧名 `-GitBashPath` 是别名 |
| `--make-command` | `-MakeCommand` | `make`；构建 shell 能找到的 GNU Make 命令或文件路径，不包含其他参数。可指定 `mingw32-make`，但仍需要 POSIX shell/工具 |
| `--jobs` | `-Jobs` | `4`；生成构建任务中的 `-j4`，表示并发执行最多 4 个 Make 作业，可按 CPU 和内存调整 |
| `--build-goal` | `-BuildGoal` | `hex`；其他可选 `binary`、`elf`、`fwo`。`elf` 由脚本映射为 Make 查询到的 ELF 路径；其余必须是当前版本存在的目标。4.5.2 使用 `hex/binary`；某些新版本提供 `fwo` |
| `--debug` | `-Debug` | `release`，即 `DEBUG=`。`INFO` 对应 `DEBUG=INFO`：保留正常优化并加调试符号；`GDB` 对应 `DEBUG=GDB`：使用源码定义的调试优化/符号 |
| `--make-arg=NAME=VALUE` | `-MakeArg` | 无；补充 Make 变量，可以重复。例如 `--make-arg=V=1`、`--make-arg=CCACHE=`。不允许通过它覆盖目标、工具链、版本检查等专用参数或注入 shell 命令 |
| `--init-submodules` | `-InitSubmodules` | 默认不执行；显式运行 `git submodule update --init --recursive`，可能访问网络并下载大量依赖，失败会停止 |
| `--refresh-only` | `-RefreshOnly` | 默认关闭；只更新编译数据库，不重写 `.clangd` 或 VS Code 文件、不检查 clangd；数据库已存在时仍需 `--force` |
| `--dry-run` | `-DryRun` | 默认关闭；只检查并展示计划，不写文件/编译/烧录/初始化子模块 |
| `--force` | `-Force` | 默认关闭；允许替换本次生成的文件，并在同目录保留带时间戳的 `.bak` |
| `--help` | `-Help` | 显示命令行帮助，不执行配置 |
| 无 | `-PythonCommand` | PowerShell 专用；指定 Python 可执行文件。省略时依次尝试 `py -3`、`python3`、`python` |

补充 Make 参数示例：

```bash
bash fast_set_up/setup-betaflight.sh --target-mcu STM32F405 --make-arg=V=1 --make-arg=CCACHE= --dry-run
```

```powershell
.\fast_set_up\setup-betaflight.ps1 -TargetMCU STM32F405 -MakeArg @("V=1", "CCACHE=") -DryRun
```

`CCACHE=` 表示显式禁用 ccache；`V=1` 显示更详细的构建命令。这些选项会进入构建任务，并用于生成对应索引。刷新索引时脚本固定 `V=1` 和 `CCACHE=`，以便收集未被缓存包装的完整编译命令，不改变其他编译选项。

### 8.2 可选烧录/调试参数

| Bash / Python 参数 | PowerShell 参数 | 默认值及具体含义 |
| --- | --- | --- |
| `--openocd` | `-OpenOCD` | 默认不启用；指定 OpenOCD 可执行文件或 PATH 命令，如 `openocd`、`D:/OpenOCD/bin/openocd.exe` |
| 无 | `-OpenOCDPath` | PowerShell 兼容参数：OpenOCD 安装根目录，自动拼接 `bin/openocd.exe` 和 `share/openocd/scripts`；与 `-OpenOCD` 互斥 |
| `--openocd-scripts` | `-OpenOCDScripts` | 无；对应 OpenOCD `-s` 搜索目录。Linux 包安装通常能使用默认搜索路径；便携版可能需要显式指定 |
| `--openocd-interface` | `-OpenOCDInterface` | `interface/cmsis-dap.cfg`；对应探针配置 `-f`。DAPLink/CMSIS-DAP 使用这个值；ST-Link 可改为 `interface/stlink.cfg` |
| `--openocd-target-cfg` | `-OpenOCDTargetCfg` | 按 STM32F4/F7/H7/G4 推导目标配置；其他目标需显式指定。可写 `stm32f4x.cfg`，会补上 `target/`；完整路径也可 |
| `--adapter-speed` | `-AdapterSpeed` | `1000` kHz，即 1 MHz 的 SWD/JTAG 时钟；不是传感器 SPI 频率，连接不稳时可降低 |
| `--gdb` | `-Gdb` | 默认查找 GCC 同目录的 `arm-none-eabi-gdb`；可指定另一 ARM GDB。指定 OpenOCD 但缺少 GDB 时仅生成烧录任务，不生成 launch.json |

只编译/代码跳转时，不需要填写本表。使用调试参数前先确认探针、MCU 和工具版本兼容，脚本的配置成功不代表硬件连接已验证。

## 9. 不通过 VS Code 的命令行编译

脚本没有实际编译；输出的 `[BUILD]` 行是本机可执行的构建命令。可以复制运行，也可以手动使用下面的形式。

### 9.1 Linux

系统编译器已匹配时，从工程根目录执行：

```bash
make -j4 CONFIG=HAJIMI_F405_PRO CONFIG_DIR=User ARM_SDK_PREFIX=arm-none-eabi-
```

如果 `mk/local.mk` 中有过时的 Windows 路径，命令行 `ARM_SDK_PREFIX` 的优先级更高，可以避免它干扰。使用指定工具链时：

```bash
export PATH="/opt/arm/gcc-10.3/bin:$PATH"
make -j4 CONFIG=HAJIMI_F405_PRO CONFIG_DIR=User ARM_SDK_PREFIX=/opt/arm/gcc-10.3/bin/arm-none-eabi-
```

同时设置 PATH 是因为某些旧源码版本检查调用的是裸命令 `arm-none-eabi-gcc`；仅改变前缀不足以让所有旧版本完成检查。

### 9.2 Windows Bash

```bash
cd /d/projects/betaflight
export PATH="/d/toolchains/gcc-10.3/bin:$PATH"
make -j4 CONFIG=HAJIMI_F405_PRO CONFIG_DIR=User ARM_SDK_PREFIX=D:/toolchains/gcc-10.3/bin/arm-none-eabi-
```

这些命令运行于 Git Bash/MSYS2 UCRT64，不是 PowerShell。PowerShell/VS Code 可通过脚本生成的任务调用同样的 Bash 构建环境。

### 9.3 Make 命令参数的含义

| 参数 | 意义 |
| --- | --- |
| `-j4` | 最多并发 4 个 Make 作业；某些旧源码内部递归目标可能再次使用不带数量的 `-j`，实际调度受源码规则影响 |
| `CONFIG=HAJIMI_F405_PRO` | 选择这个名字的板级配置；不是设置一个普通 C 宏 |
| `CONFIG_DIR=User` | 配置根目录，最终寻找 `User/configs/HAJIMI_F405_PRO/config.h` |
| `BETAFLIGHT_CONFIG=User` | 当前 4.5.2 中也可作为配置根目录来源；为了明确覆盖已有设置，脚本直接使用 `CONFIG_DIR` |
| `ARM_SDK_PREFIX=.../arm-none-eabi-` | 工具名前缀，末尾保留连字符；Make 会拼接 `gcc`、`objcopy` 等后缀 |
| `TARGET=STM32F405` | 不选板级配置时构建平台目标；不能与非空 `CONFIG` 一起传入 |
| `DEBUG=INFO` / `DEBUG=GDB` | 按源码提供的规则添加符号或使用调试优化；普通发行构建不传或者传 `DEBUG=` |
| `V=1` | 增加输出详细程度，显示实际编译/链接命令 |
| `hex` | 构建 HEX 格式固件；有些版本默认目标已是它 |
| `clean` | 清理当前所选目标；应带上与构建相同的 `CONFIG` / `CONFIG_DIR` / 工具链参数 |
| `-n` | 打印计划执行的配方；不要把它当作安全沙箱，Make 解析期 shell 命令和递归 Make 仍可能执行 |
| `-B` | 认为目标需要重新构建，预览或执行所有编译命令；普通增量编译通常不需要 |

平台测试示例：

```bash
make -j4 TARGET=STM32F405 ARM_SDK_PREFIX=arm-none-eabi-
```

清理选中板子的构建产物：

```bash
make CONFIG=HAJIMI_F405_PRO CONFIG_DIR=User ARM_SDK_PREFIX=arm-none-eabi- clean
```

`clean` 会删除该目标的构建产物，之后可重新编译恢复；不是清理源码。不要随意执行 `clean_all` 或手动删除宽泛目录。

### 9.4 编译结果

成功构建通常在 `obj/` 下生成 HEX，在 `obj/main/` 下生成 ELF。脚本的 `[ELF]` / `[HEX]` 输出是 Make 查询到的实际路径，不把版本号写死。

当前 4.5.2 自定义板示例：

```text
obj/betaflight_4.5.2_STM32F405_HAJIMI_F405_PRO.hex
obj/main/betaflight_STM32F405_HAJIMI_F405_PRO.elf
```

- HEX：通常用于固件烧录。
- ELF：含链接后的程序、符号等，用于调试；源级调试还需要编译时生成调试信息。
- 实际名字可能受版本、配置、修订号等影响，不能长期复制旧版本文件名。

确认构建返回成功、没有内存溢出，且编译命令确实选中了自己的 `CONFIG`。首次硬件验证务必拆除桨叶，检查传感器方向、接收机、电机输出等；编译通过不能证明可以安全起飞。

## 10. VS Code 编译与代码跳转

用 VS Code **打开工程根目录**，不是只打开 `fast_set_up/` 或某一个源文件。

### 10.1 启动并验证语言服务

1. 安装、启用 `llvm-vs-code-extensions.vscode-clangd` 扩展；远程窗口必须安装到当前 WSL/SSH 环境。
2. 打开一个实际参与构建的 `.c` 文件，例如 `src/main/main.c`。首次后台索引可能需要一些时间。
3. `Ctrl+Shift+P` → `clangd: Restart language server` 重启 clangd，或执行 `Developer: Reload Window` 重载窗口。
4. 在“输出”面板选择 clangd 扩展的语言服务器日志（通常为 `Clang Language Server`），检查实际程序路径、编译数据库路径和编译命令。需要更详细日志时，临时在 `clangd.arguments` 中加 `--log=verbose`，然后重启。
5. 在函数/变量上按 `F12` 或 `Ctrl+点击` 跳到定义，`Shift+F12` 查看引用；将鼠标放到符号上查看类型、签名和已有注释。clangd 不会自动生成算法原理说明。
6. `Ctrl+Shift+B` 执行 `Betaflight: build`，用 ARM GCC 构建所选板子。`Tasks: Run Task` 还可选择清理当前目标、刷新代码索引。

`.c` 文件的日志应使用选定目标的编译命令，而不是 `Generic fallback command`。`--dry-run` 不生成任何配置，不能代替正式执行。Microsoft C/C++ 输出“已禁用 intelliSenseEngine”在这里是预期结果；必须另有正常启动的 clangd 提供语言服务。

### 10.2 配置文件和参数分别负责什么

| 文件 | 作用 |
| --- | --- |
| `compile_commands.json` | 记录所选板子的实际 GCC 编译参数、宏、头文件目录及源文件；clangd 的主要输入 |
| `.clangd` | 仅调整 clangd 解析：启用源码 Clang 分支需要的 Blocks 语法，过滤少量 GCC/LTO 参数；ARM 目标由实际编译命令和 GCC 查询推导 |
| `.vscode/settings.json` | 选择 clangd 程序、编译数据库、GCC 查询白名单；关闭重复的 C/C++ 语言服务 |
| `.vscode/extensions.json` | 推荐安装 clangd 扩展，不会自行安装程序或扩展 |
| `.vscode/tasks.json` | 调用 ARM GCC/Make 编译、清理和刷新索引；与 clangd 的解析分开 |

脚本生成的工作区设置类似下面这样，**路径均由实际安装位置生成，请勿直接照抄示例路径**：

```json
{
  "clangd.path": "/usr/bin/clangd",
  "clangd.arguments": [
    "--background-index",
    "--enable-config",
    "--header-insertion=never",
    "--compile-commands-dir=/path/to/betaflight",
    "--query-driver=/opt/arm/gcc-10.3/bin/arm-none-eabi-gcc,/opt/arm/gcc-10.3/bin/arm-none-eabi-g++"
  ],
  "clangd.inactiveRegions.useBackgroundHighlight": false,
  "clangd.inactiveRegions.opacity": 0.55,
  "C_Cpp.intelliSenseEngine": "disabled",
  "C_Cpp.autocomplete": "disabled",
  "C_Cpp.errorSquiggles": "disabled",
  "editor.hover.enabled": true
}
```

Windows 生成相应的 `D:/.../clangd.exe`、`D:/.../arm-none-eabi-gcc.exe` 等路径；WSL 生成 Linux 路径。clangd 路径允许空格，但工程和 GCC 路径仍受第 8 节的 Make 路径限制。

| clangd 参数/设置 | 具体含义 |
| --- | --- |
| `clangd.path` | 本环境的语言服务器程序文件，不是固件编译器 |
| `--background-index` | 后台索引编译数据库中的源文件，为跨文件跳转和引用查找提供信息 |
| `--enable-config` | 启用 `.clangd` 等配置文件；某些较新版本默认开启，仍显式指定 |
| `--header-insertion=never` | 补全时不自动插入 `#include`，避免修改嵌入式工程的包含顺序 |
| `--compile-commands-dir=<目录>` | 指定包含 `compile_commands.json` 的目录，不是 JSON 文件路径 |
| `clangd.inactiveRegions.useBackgroundHighlight=false` | 对未激活的条件编译分支使用透明度，不额外涂背景或更改主题语法颜色 |
| `clangd.inactiveRegions.opacity=0.55` | 未激活区域的不透明度为 55%；范围为 0～1，数值越小越淡 |
| `--query-driver=<路径1>,<路径2>` | 允许 clangd 执行这些可信 GCC/G++ 驱动，查询目标和系统头文件目录；实际查询对象来自编译数据库的编译器路径 |
| `--log=verbose` | 可选的详细日志，用于排查路径、命令和驱动查询问题；不是构建参数 |
| `editor.hover.enabled` | 开启 VS Code 的悬停显示，不会替代语言服务器 |

`--query-driver` 是**程序执行白名单**，不应设成 `*` 或允许项目中的任意文件。本脚本只允许所选工具链的两个具体程序路径；更换工具链后须完整重新配置。它不会让 GCC 接管 clangd 的解析器，也不会通过重新编译整个固件来提供补全。机制见 [clangd 系统头文件说明](https://clangd.llvm.org/guides/system-headers)。

生成的 `.clangd` 内容如下：

```yaml
CompileFlags:
  Add: ["-fblocks"]
  Remove:
    - "-Werror"
    - "-Wunsafe-loop-optimizations"
    - "-fuse-linker-plugin"
    - "-flto"
    - "-flto=*"
    - "-fno-fat-lto-objects"
    - "-fsingle-precision-constant"
    - "-fno-tree-loop-distribute-patterns"
    - "--specs=*"
```

`Add: ["-fblocks"]` 只让 clangd 解析 `build/atomic.h` 在 `__clang__` 分支中使用的 Blocks 语法，不给 ARM GCC 添加参数，也不链接 Blocks 运行库。ARM 目标由数据库中的 `arm-none-eabi-gcc` 和 `--query-driver` 查询推导，MCU/FPU 继续使用 `-mcpu`、`-mfpu` 等原参数。不要再手动添加 `--target=arm-none-eabi`：较新 clangd 可能把它作为 `-target` 传给 GCC，导致头文件查询失败。`Remove` 只影响编辑器，不改变正式构建的警告、优化或链接设置。不要删除全部 `-I`/`-D`、强行定义全部驱动宏，或用全局屏蔽诊断代替修正配置。规则格式见 [clangd 配置说明](https://clangd.llvm.org/config)。

Betaflight 的编译参数可能包含 GCC 专用特性；clangd 使用 Clang 解析器，诊断不一定与 GCC 完全相同。遇到差异应先确认真实构建结果，再做针对性的解析配置；本脚本面向 ARM 固件，主机单元测试/SITL 应使用自己的数据库和配置，不能套用这里的 ARM 目标。

### 10.3 为什么使用编译数据库？

Betaflight 大量使用 `#ifdef USE_...`。只有 MCU 的几个宏和一个笼统的 `src/**` 路径，不足以准确解析驱动。

本脚本从当前版本、当前 `CONFIG` 和构建选项的实际命令生成 `compile_commands.json`；其中的 `-DUSE_CONFIG` 和配置目录 `-I...` 让 `platform.h` 按源码正常包含板级配置。不单独猜测所有传感器宏，也不强行把 `config.h` 提前包含进每个源文件。

对数据库中有记录的源文件，clangd 使用对应的编译命令；头文件通常借用关联源文件的命令，没有记录的文件也可能借用相近文件的命令或回退。因此，未参与构建的驱动不能保证所有条件分支都“点亮”。不要为某个文件的跳转效果而给固件强加无关硬件宏。

如果新版本生成的头文件/依赖尚不存在，先正常构建一次，再刷新索引。不要为了消除灰色代码而随意打开与固件构建不一致的 `USE_...` 宏。

### 10.4 在命令行检查 clangd 解析

这一步不依赖 VS Code，可以区分“程序/数据库有问题”和“编辑器扩展未启动”。先正式运行配置脚本；必要时构建一次以生成缺失头文件。

Linux/WSL 示例，从工程根目录运行，把工具链目录和 clangd 程序改成工作区设置中的实际路径：

```bash
ARM_GCC_BIN="/opt/arm/gcc-10.3/bin"
clangd \
  --check=src/main/main.c \
  --compile-commands-dir="$PWD" \
  --enable-config \
  --query-driver="${ARM_GCC_BIN}/arm-none-eabi-gcc,${ARM_GCC_BIN}/arm-none-eabi-g++"
```

原生 Windows PowerShell 示例：

```powershell
& "D:/tools/clangd/bin/clangd.exe" `
  --check="D:/projects/betaflight/src/main/main.c" `
  --compile-commands-dir="D:/projects/betaflight" `
  --enable-config `
  --query-driver="D:/toolchains/gcc-10.3/bin/arm-none-eabi-gcc.exe,D:/toolchains/gcc-10.3/bin/arm-none-eabi-g++.exe"
```

`--check=<源文件>` 只解析指定文件并输出诊断，检查后退出，不启动编辑器服务、不生成 HEX、不烧录。`ARM_GCC_BIN` 是 Bash 的临时变量，`$PWD` 是当前工作目录；Windows 的 `&` 表示执行引号包住的程序路径。其余参数的含义见第 10.2 节。

检查输出应能找到正确的编译数据库、所选板子的命令和 ARM GCC 系统头文件目录；如果出现 `Generic fallback command`、无法执行驱动或找不到 `stdint.h`，优先按第 12 节修正路径和白名单。即便检查无错误，也还需实际 GCC 编译验证；后台跨文件索引和 VS Code 扩展的工作状态需要在编辑器内确认。

### 10.5 何时需要重新配置？

- 切换源码版本、目标板、工具链或 clangd 程序路径：重新运行完整配置脚本，确认后加 `--force`。
- 改动 Makefile 默认参数或增减源文件，但配置脚本参数不变：使用原来的参数刷新索引。
- 改动脚本的 `--debug`、`--make-arg`、`--build-goal` 等参数：完整重新配置，让构建任务和数据库保持一致。
- 仅修改同一个 `config.h` 内的宏或引脚：通常编辑器会重新解析，但应重建固件；路径/构建参数变更时仍需刷新。
- 工程搬家，或 Windows/Linux 来回使用：重新生成，不能沿用旧机器的绝对路径。

仅刷新数据库：

```bash
bash fast_set_up/setup-betaflight.sh --board-name HAJIMI_F405_PRO --config-root User --refresh-only --force
```

```powershell
.\fast_set_up\setup-betaflight.ps1 -BoardName HAJIMI_F405_PRO -ConfigRoot User -BashPath "C:/msys64/usr/bin/bash.exe" -RefreshOnly -Force
```

若完整配置时指定了工具链、调试选项或额外 Make 参数，刷新时也要携带同样参数。VS Code 的 `Betaflight: refresh code index` 任务会复用配置时的构建参数，并备份旧数据库。

`--refresh-only` 不更新 `.clangd`、构建任务、clangd 程序路径或 GCC 查询白名单。因此，换板/换工具链/换环境时应完整重新配置，不要只刷新数据库后继续使用旧任务。刷新后若 clangd 未重新加载命令，重启语言服务器。

### 10.6 未激活的条件编译代码变成绿色注释色

例如启用 `CONFIG` 构建时，编译命令包含 `-DUSE_CONFIG`，因此
`#if !defined(USE_CONFIG)` 中的代码不参与当前编译。它不是注释，也不表示
其中所有宏都未定义：同名宏可能在所选板子的 `config.h` 中另行定义。

clangd 14 将这类区域作为 `comment` 语义标记发送给编辑器；Dark+ 等主题会
把整段染成绿色。clangd 17+ 提供独立的 `textDocument/inactiveRegions` 通知，
clangd 扩展据此保留普通语法颜色、只降低透明度。官方实现见
[旧版标记逻辑](https://github.com/llvm/llvm-project/blob/release/14.x/clang-tools-extra/clangd/SemanticHighlighting.cpp)
与 [扩展透明度逻辑](https://github.com/clangd/vscode-clangd/blob/master/src/inactive-regions.ts)。

本脚本生成第 10.2 节的透明度设置，并检查 clangd 至少为 17。修正 `clangd.path`
后，在命令面板执行 **clangd: Restart language server**；若仍使用旧进程，
执行 **Developer: Reload Window**。应同时保留激活代码的高亮和真实注释的颜色。
不要为改变颜色删除 `USE_CONFIG`、启用所有传感器宏或关闭语义高亮。

本工程还可用 LSP 探针检查截图对应的 `common_pre.h` 分支：

```bash
python3 -B fast_set_up/check_clangd_inactive_regions.py \
  --clangd "$HOME/opt/clangd/clangd_18.1.3/bin/clangd" \
  --expect-inactive-regions
```

`-B` 不生成 Python 字节码缓存；`--clangd` 选择要测试的语言服务器；
`--expect-inactive-regions` 要求收到独立区域通知、该区域没有 `comment` 语义标记，
且驱动翻译单元无错误，否则失败退出。`--project-path` 可指定工程根目录，
默认由脚本位置推导。探针读取已有工作区参数和源文件，不改宏、不编译、不烧录。
协议测试通过不能替代编辑器中的实际视觉确认。

## 11. 烧录与 SWD 调试

这是可选步骤，编译和代码跳转不依赖它。烧录会替换飞控中的程序，操作前备份飞控配置、核对固件和目标板，拆除桨叶。

### 11.1 常规 USB 烧录

可以使用与你的固件版本匹配的 Betaflight Configurator，选择本地 HEX 烧录。USB DFU、串口驱动和设备权限需按实际操作系统配置。本脚本不安装 USB 驱动，也不自动进入 DFU。

### 11.2 使用 DAPLink / CMSIS-DAP 或 ST-Link

连接探针的 SWDIO、SWCLK、GND，并按原理图连接目标参考电压/复位。不要不经确认同时从探针和其他电源供电；H7 等芯片不能照抄 F405 的所有配置。

Linux 示例：

```bash
sudo apt install openocd
bash fast_set_up/setup-betaflight.sh \
  --board-name HAJIMI_F405_PRO --config-root User \
  --debug GDB --openocd openocd \
  --openocd-target-cfg target/stm32f4x.cfg \
  --adapter-speed 1000 --force
```

Windows 示例：

```powershell
.\fast_set_up\setup-betaflight.ps1 `
  -BoardName HAJIMI_F405_PRO -ConfigRoot User `
  -ToolchainPath "D:/toolchains/gcc-10.3" `
  -ClangdPath "D:/tools/clangd/bin/clangd.exe" `
  -BashPath "C:/msys64/usr/bin/bash.exe" `
  -Debug GDB `
  -OpenOCDPath "D:/OpenOCD" `
  -OpenOCDTargetCfg "target/stm32f4x.cfg" `
  -AdapterSpeed 1000 -Force
```

ST-Link 把探针参数改为 `--openocd-interface interface/stlink.cfg` / `-OpenOCDInterface "interface/stlink.cfg"`。OpenOCD 版本需实际支持对应 MCU/探针，不是任意版本都能使用所有芯片。

Linux 的调试器 USB 权限通常应通过发行版/OpenOCD 提供的 udev 规则配置；不要以 root 启动整个 VS Code。Windows 按探针和 OpenOCD 的要求安装对应驱动。

生成后，`Betaflight: flash (OpenOCD)` 会先构建，再运行烧录、校验和复位。脚本本身不会调用这个任务，也不生成全片擦除任务。

### 11.3 GDB 调试

确保有可运行的 ARM GDB：

```bash
arm-none-eabi-gdb --version
```

找不到时，可安装对应工具链中的 GDB，或用 `--gdb` 指向可用的 ARM GDB。例如一些 Linux 发行版提供 `gdb-multiarch`；它仍需能运行并支持 ARM 目标。

安装 `marus25.cortex-debug`，使用 `DEBUG=GDB` 或 `DEBUG=INFO` 重新编译。使用优化构建时，变量可能显示为 optimized out，单步也不一定逐行执行。

打开调试面板，选择 `Betaflight: OpenOCD`，按 `F5`。生成的启动配置会先构建，并可能向硬件下载程序、复位和运行到 `main`；不要把 `F5` 当作只读操作。探针和芯片参数详见 [Cortex-Debug 配置说明](https://github.com/Marus/cortex-debug/blob/master/debug_attributes.md)。

调试用固件不要直接当作正式飞行固件。恢复发行构建时重新选择 `--debug release`，必要时先清理同一目标再编译。

## 12. 常见问题

### GCC 版本不匹配

查看 `mk/tools.mk` 的要求，再运行指定编译器 `-dumpversion`。更换匹配的工具链，不建议通过覆盖 `GCC_REQUIRED_VERSION` 强行通过检查；“能链接”不代表不匹配版本已经验证。

脚本默认搜索不到匹配版本时会停止，不会自动联网下载安装。

### failed to detect operating system / uname not found

Windows 必须使用正确的 Git Bash/MSYS2 UCRT64，不是纯 PowerShell 或普通 MSYS 模式。Linux 用本机 Make。脚本拒绝把原生 Windows 和 WSL 混在一起。

### make 找不到 / 只有 Git Bash

Git Bash 不保证提供 Make。安装 GNU Make，检查 Bash 中 `make --version`；必要时用 `-MakeCommand` 指定 MSYS2 的 Make 文件。安装“主机 GCC”并不能代替正确的 ARM 编译器。

### config.h 找不到 / 改了引脚但固件没有变化

检查以下对应关系：

```text
--board-name HAJIMI_F405_PRO → CONFIG=HAJIMI_F405_PRO
--config-root User          → CONFIG_DIR=User
实际文件                    → User/configs/HAJIMI_F405_PRO/config.h
```

仅执行 `make STM32F405`、仅编辑 `.clangd` 或旧的 `.vscode/c_cpp_properties.json` 都不等于选择了板级配置。检查默认任务是否包含 `CONFIG=...`。

### 新版配置仓库在 4.5.2 上找不到板名

检查平铺/制造商分组布局，以及配置宏是否属于同一固件版本。`make configs` 不保证自动拿到兼容 4.5.2 的历史配置。不要仅为了匹配目录把不兼容的新配置直接用于实机。

### 编译时突然出现大量 CMSIS / 驱动类型错误

先看日志中的第一个错误，而不是只看最后的连锁报错。例如配置文件中的 `/   *` 不是合法的 `/*` 注释开头，会让后续头文件解析一起失败。GCC 预处理能够读到宏、或者脚本生成了编译数据库，并不代表 C 语法检查和固件链接已经通过。应修正最先报告的源码语法错误，再重新编译。

### clangd was not found / 版本检查失败

程序和 VS Code 扩展缺一不可。Linux 用 `command -v clangd`、`clangd --version` 检查；有些系统的命令叫 `clangd-18` 等，使用 `--clangd-path` 指定它。Windows 用完整路径运行 `clangd.exe --version`，配置脚本用 `-ClangdPath` 指定。不要传 `clang` 或 `arm-none-eabi-gcc`；本脚本要求 clangd 17+，旧版本的未激活区域显示问题见第 10.6 节。

脚本在完整配置时先检查 clangd，缺失则停止，不先写入禁用 C/C++ 的设置；它不会为了通过检查自动下载软件。仅执行 `--refresh-only` 可以在不安装 clangd 的环境更新数据库，但不会配置代码跳转。

### C/C++ 日志显示“已禁用 intelliSenseEngine”，仍不能跳转

使用 clangd 时禁用该引擎是正常的，不应重新开启两个语言服务器。检查 clangd 扩展是否安装、启用在当前窗口所在环境，`clangd.path` 是否可以运行，以及“输出”中的 clangd 日志；必要时重启 clangd。如果只有旧的 C/C++ 配置而没有已启动的 clangd，禁用 C/C++ 就会导致没有任何语言服务。

WSL 窗口不能使用 Windows 用户设置中的 `D:/.../clangd.exe`。完整运行 Linux 配置脚本会在工作区写入 Linux `clangd.path`；仅刷新数据库不会覆盖这个设置。也要检查用户级 clangd 配置或其他扩展是否另行覆盖了构建参数。

### 找不到 stdint.h / 系统头文件，或读取了错误的板子

检查 `compile_commands.json` 中该 `.c` 文件的 `arguments[0]`：必须是当前环境实际可运行的 ARM GCC 绝对路径，且与 `--query-driver` 白名单一致。然后检查 clangd 日志中的系统头文件查询结果。工程搬家、换工具链或 Windows/WSL 切换后要完整重配，不能只修改旧的 `c_cpp_properties.json`。

数据库选中的板子也要与构建任务一致。例如当前编辑 H743/BMI088，而数据库仍记录 F405，则按第 7.5 节切换。数据库必须放在 `--compile-commands-dir` 指向的目录；对确实参与构建的 `.c` 文件出现 `Generic fallback command` 时，检查数据库是否生成、路径是否正确以及是否有该文件记录。

### 代码仍有红线、未知参数，或驱动代码变灰

先确保命令行 GCC 可构建，再运行第 10.4 节的 clangd 检查。确认 `.clangd` 已加载，编译器、板级配置和数据库路径都正确；缺生成头文件时先构建。对仍不兼容的 GCC 参数，查明具体参数后只做必要的 clangd 过滤，不要删除全部宏或屏蔽所有诊断。clangd 解析通过不能替代真实固件编译。

目标没有启用的驱动分支变灰可能是正常结果；未构建文件借用的解析命令也可能不同。修改构建选项后刷新索引，不要同时让多个 C/C++ 语言服务互相覆盖配置。F12 对函数指针有时跳到成员声明而不是运行时选择的实现，此时应继续查找指针赋值及对应的驱动检测分支。

### 配置脚本报告文件已存在

先用 `--dry-run` 查看计划；明确要替换时用 `--force`。旧文件在同目录的带时间戳 `.bak` 中，可复制回来恢复。反复刷新也会产生数据库备份，需要时自行整理。

配置失败时脚本返回非零，不继续写一套看似成功的索引。若不提供 OpenOCD，不生成新调试配置；旧调试文件保留，需要使用时先重新配置。

### ccache 权限或缓存目录错误

可以指定自己有写权限的 `CCACHE_DIR`，或使用 `--make-arg=CCACHE=` 禁用缓存。不要依赖另一用户的缓存权限，也不要为了编译以 root 运行整个工程。

### 从脚本复制命令，但输出版本或板名不对

切分支或改配置后重新运行配置脚本。已有 `mk/local.mk` 可能记录旧路径；脚本通过命令行工具链参数覆盖它，不自动修改该文件。普通手动命令也应同步工具链 PATH/前缀和 `CONFIG_DIR`。

### OpenOCD / GDB 连接失败

先分别运行 `openocd --version` 和 ARM GDB 的 `--version`。检查探针驱动/权限、SWD 接线、参考电压、芯片配置和时钟；可以降低 `--adapter-speed`。硬件连接失败与代码跳转配置无关。

## 13. 验证脚本与参考资料

从工程根目录运行：

```bash
python3 -B -m unittest discover -s fast_set_up -p 'test_*.py' -v
bash -n fast_set_up/setup-betaflight.sh
shellcheck fast_set_up/setup-betaflight.sh
```

`-B` 对 Python 表示不写 `__pycache__`；与 Make 的 `-B` 含义不同。`unittest discover` 查找指定目录和文件模式的测试，`-v` 显示详细测试结果。`bash -n` 检查 shell 语法；`shellcheck` 是可选静态检查工具。

Windows 可用 `py -3 -B -m unittest discover -s fast_set_up -p "test_*.py" -v`；使用 POSIX 模拟编译器的测试会在原生 Windows 跳过。测试包含路径、GCC/clangd 版本、配置匹配、查询白名单、clangd 设置与扩展推荐、参数解析和文件备份保护。模拟工具测试不代替真实 clangd、Windows 构建、VS Code 交互或硬件测试；真实解析检查见第 10.4 节。

参考：

- [Betaflight 源码](https://github.com/betaflight/betaflight)：以所选版本的 Makefile、`mk/tools.mk` 和 `mk/config.mk` 为准。
- [Arm 历史工具链下载入口](https://developer.arm.com/additional-resources/downloads-legacy-gnu-toolchain-for-embedded-processors)与[较新工具链下载入口](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads)：按源码要求选择发行版、主机系统和 `arm-none-eabi` 目标，手动安装见第 4.1 / 5.1 节。
- [MSYS2 安装说明](https://www.msys2.org/)与[环境区别](https://www.msys2.org/docs/environments/)：Windows 的 POSIX 工具和 UCRT64 环境。
- [clangd 安装说明](https://clangd.llvm.org/installation)与[官方预编译包](https://github.com/clangd/clangd/releases)：各平台的语言服务器安装。
- [VS Code clangd 扩展](https://github.com/clangd/vscode-clangd)：编辑器连接、设置和与其他语言服务的冲突处理。
- [clangd 项目配置](https://clangd.llvm.org/config)与[系统头文件查询](https://clangd.llvm.org/guides/system-headers)：`.clangd`、编译命令和 `--query-driver` 的关系。
- [Cortex-Debug 调试参数](https://github.com/Marus/cortex-debug/blob/master/debug_attributes.md)：OpenOCD、GDB 和启动配置。

最后更新：2026-10-12。
