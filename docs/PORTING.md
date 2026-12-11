# 适配结构与上游同步

本仓库是 [HachimoDock](https://github.com/ai-maker-lab/HachimoDock) 的硬件适配分支，给两块接 YDP430BT009-V1 屏幕的 ESP32-P4 板子用。这份文档说明适配代码放在哪里、怎么跟原程序保持关系、怎么加一块新板。

## 仓库与分支

| 名称 | 作用 |
| --- | --- |
| 远端 `origin` | 本适配的公开仓库 [Elon-Smith/HachimoDock](https://github.com/Elon-Smith/HachimoDock)，是原程序的 fork。`main`、`dev` 和实机验证标签推送到这里 |
| 远端 `upstream` | 原程序，只读。push 地址已禁用，不向它推送 |
| `main` | 主程序。只前进到在实机上验证过的提交 |
| `dev` | 开发分支。改动先落在这里，实机通过后并入 `main` |
| `sync/v0.1.xxx` | 跟进一次原程序发布的临时分支，并回 `dev` 后可删除 |
| 标签 `v0.1.292` | 当前同步到的上游版本，固件 R326 |
| 标签 `v0.1.282` | 上一次同步的上游版本，固件 R321 |
| 标签 `v0.1.265` | 适配最初基于的上游版本，固件 R313 |
| 标签 `gy430-verified-r326-20261211` | GY 上实机验证过的 R326 固件所对应的提交 |
| 标签 `gy430-verified-r321-20261202` | GY 上实机验证过的 R321 固件所对应的提交 |
| 标签 `gy430-verified-keys-20261208` | GY 上实机验证过实体按键的固件所对应的提交 |
| 标签 `pico430-verified-r321-20261202` | Pico 上实机验证过的 R321 固件所对应的提交 |
| 标签 `pico430-verified-20261202` | Pico 首次实机通过的提交 |
| 标签 `pico430-verified-softback-20261202` | Pico 上验证过返回键的固件所对应的提交 |
| 标签 `archive/*` | 整理前的旧分支位置，只作留档 |

公开仓库只带两个 `*-verified-r321-*` 标签、`gy430-verified-keys-20261208` 和 `gy430-verified-r326-20261211`，其余标签只在维护者本地。从公开仓库克隆后，先加上原程序远端并取回上游标签，下面的命令和同步步骤才能照做：

```powershell
git remote add upstream https://github.com/ai-maker-lab/HachimoDock.git
git remote set-url --push upstream DISABLED_no_push_to_upstream
git fetch upstream --tags
```

查看适配相对原程序改了什么：

```powershell
git diff --stat upstream/main dev
```

## 三层开关

适配代码按“改的是谁的特性”分三层，各用一个编译开关。

| 开关 | 含义 | 在哪里定义 |
| --- | --- | --- |
| `PET_P4_PANEL_YDP430` | 用的是这块屏：480×800 竖屏横放、供应商初始化序列、黑边触控 | `firmware/CMakeLists.txt` 由板型推导，不手写 |
| `PET_P4_GY430`、`PET_P4_PICO430` | 板子自身的差异：Flash 容量、分区、TF 卡、无线、设置页 | `firmware/boards/ydp430.ini` 的 `custom_p4_*` 选项 |
| `PET_P4_SOFT_BACK` | 没有实体按键时的触屏返回键，临时功能 | `firmware/boards/ydp430.ini` 的 `[ydp430]` 段 |

写代码时的判断标准：换一块板但还用这块屏，这段代码要不要保留。要保留就用 `PET_P4_PANEL_YDP430`，否则用板型开关。`bsp/display.h` 里有一条编译期检查，板型开关打开而面板开关没有推导出来时构建会直接报错。

## 文件位置

只属于适配、原程序里没有的文件：

| 文件 | 内容 |
| --- | --- |
| `firmware/boards/ydp430.ini` | 四个构建目标 |
| `firmware/boards/esp32-p4-gy-16mb.json`、`firmware/partitions.gy16.csv`、`firmware/config/gy430.defaults` | GY 的 16 MB 板型、分区和 SDK 配置 |
| `firmware/components/esp32_p4_wifi6_touch_lcd_4_3/include/bsp/ydp430_geometry.h` | 面板尺寸、画布映射、黑边触控规则 |
| `firmware/components/esp32_p4_wifi6_touch_lcd_4_3/priv_include/st7102_ydp430_init.h` | 供应商显示初始化序列 |
| `firmware/main/pet_p4_soft_back.h` | 触屏返回键 |
| `firmware/main/gy430_card.*` | GY 的 TF 卡资源 |
| `firmware/tools/ydp430_flash.py` | 首次完整烧录的实现，`gy430_flash.py` 和 `pico430_flash.py` 是只绑定板型的入口 |
| `firmware/tools/ydp430_usb_update.py` | 已烧录过的板子通过 USB 换应用镜像，包住原程序的 `preserving_ota.py` |
| `firmware/tools/ydp430_watch.py` | 实机验证时只读地记录页面、输入事件和健康计数 |
| `firmware/tools/ydp430_upstream_check.py` | 合并上游发布前的只读检查：新发布、冲突、双方都改过的文件和高风险区 |
| `firmware/tools/package_gy430.py`、`package_pico430.py`、`build_gy430_card.py` | 打包。两块板交付内容不同，各自一份 |
| `firmware/tests/gy430_port_test.py`、`pico430_port_test.py`、`soft_back_test.py`、`ydp430_usb_tools_test.py`、`ydp430_upstream_check_test.py` | 主机测试 |
| `firmware/tests/ydp430_fork_guard_test.py` | 守护测试：检查原程序文件里的适配小段还在，合并后必跑 |
| `docs/hardware/` | 两块板的说明、返回键说明、GY 接线图 |

原程序的文件里只留开关包住的小段改动。`firmware/platformio.ini` 只多一行 `extra_configs`，`st7102.c` 只多一处 `#include`。改原程序文件时保持这个原则：新增的内容放进上面这些自有文件，原文件里只留调用点。

## 加一块用同一块屏的新板

1. 在 `firmware/boards/ydp430.ini` 里加目标，设一个新的 `custom_p4_<板名> = 1`，`build_flags` 引用 `${ydp430.build_flags}`。
2. 在 `firmware/scripts/platformio_add_p4_toolchain.py` 里把这个选项传成环境变量，在 `firmware/CMakeLists.txt` 里定义板型开关，并把它加进推导 `PET_P4_PANEL_YDP430` 的那一行条件。
3. 显示、触控、返回键不用再改。只处理这块板自己的差异。
4. 在 `firmware/tools/ydp430_flash.py` 里加一个 `Board`，再加一个三行的入口脚本。

## 跟进原程序的新版本

### 长期规则

- 只跟原程序的发布标签（`v0.1.xxx`），不跟两次发布之间的提交。每月跑一次 `ydp430_upstream_check.py` 看有没有新发布；用不到的更新可以跳过，不必每版都追。
- 只维护 GY。Pico 的目标和代码留在仓库里，但从 0.1.292 起同步时不再构建、不再实机验收，`pico430_port_test.py` 里只影响 Pico 的失败只记录、不阻塞。
- 只用从本仓库构建的桌面端。原程序的官方安装包和本仓库的桌面端标识相同（`com.petmanager.desktop`），装上去会直接替换掉。误装了就重装本仓库的安装包；GY 固件会拒收不是 `pet_p4_gy430_runtime` 项目、版本号不以 `-gy430` 结尾的镜像（`pet_p4_ota.c`），不会被刷成原程序的通用固件。
- 客户端和固件都没有自动更新：桌面端没有自更新，固件不会自己联网升级，设备升级都要在桌面端手动点。
- 每个实机验证过的版本，把两个 GY 镜像和 `SHA256SUMS.txt` 存到 `D:\HachiBuild\images\<提交>\`，至少保留最近两版。USB 应用升级总是写另一个 OTA 槽，上一版留在原槽；出问题时用 `ydp430_usb_update.py` 写回上一版的归档镜像。

### 同步步骤

1. `git fetch upstream --tags`，然后 `python firmware/tools/ydp430_upstream_check.py` 列出没合并的发布，再对选中的标签跑 `python firmware/tools/ydp430_upstream_check.py v0.1.xxx`。报告给出试合并的冲突文件、双方都改过的文件、高风险区改动和建议的固件版本号。它只读，不动工作树和分支。
2. 从 `dev` 拉出 `sync/v0.1.xxx`，`git merge v0.1.xxx`。冲突按“原程序的改动全收，适配的小段重新套上”处理。自有文件不会冲突。报告里的高风险区即使合并没有冲突也要逐个看。
3. 把 `firmware/boards/ydp430.ini` 里的版本号改成报告建议的值。原程序改了 `idf_component.yml` 或锁文件时，按下面“依赖锁”一节重新核对四个锁。
4. 按下面的验收清单逐项通过后，把同步分支并回 `dev`，`main` 快进，打标签 `gy430-verified-<固件修订>-<日期>`，在“同步记录”加一行。每次推送到 `origin` 前先确认。`upstream` 永不推送。

以后如果出现大面积冲突，先确认合并基准是不是上一次同步到的那个上游提交（报告第一行会写出来）。

### 验收清单

| 阶段 | 内容 | 通过标准 |
| --- | --- | --- |
| 主机测试 | 适配测试（含守护测试）和上游 `firmware/tests` | 适配测试全过；上游测试的失败集合与上游标签自身一致 |
| 固件构建 | `esp32_p4_gy430_v1`、`esp32_p4_gy430_v3`，两棵工作树同一干净提交 | 标识不带 `-dirty`，锁文件没被改写；应用小于 3.5 MiB 槽，记下余量 |
| 桌面端 | 带两个 GY 镜像的安装包；桥接测试和 Rust 固件测试 | 失败集合不比上一版多 |
| GY 实机 | USB 应用升级 | 亮屏；触控与两侧黑边；返回键；三颗按键；摇杆四向；配网保留；桌面端连接并显示按键设置；Claude 设备卡片。`ydp430_watch.py` 记录 10 分钟，故障复位不增加，触控错误为 0 |
| 收尾 | 归档镜像、标签、GY430.md“实机状态”、同步记录 | — |

### 同步记录

| 日期 | 原程序 | 固件 | 适配提交 | 结果 |
| --- | --- | --- | --- | --- |
| 2026-12-02 | 0.1.282 | R321 | `e38360f` | GY、Pico 实机通过 |
| 2026-12-11 | 0.1.292 | R326 | `62bbbb6` | GY 实机通过；Pico 未构建。7 个冲突；跟进了新的 24 fps 默认动画，GY 卡资源哈希重新生成；GY 起需 Mirui 精灵栈的 Rust 构建 |

### 历次同步遇到的事

- 0.1.292：原程序换了默认动画，`gy430_card_hashes.h` 要用 `build_gy430_card.py --update-hashes` 重新生成，`gy430_port_test.py` 里机内 7 段动画的字节数随之更新，用户的 TF 卡要重写资源（见 [GY430 说明](hardware/GY430.md)）。原程序给 WiFi6 目标加了 Mirui 精灵栈，GY 继承它，构建要多装 Rust 1.97.0 和 RISC-V 目标。客户端准备脚本要求内置的通用镜像与源码同版本，要先运行 `pc/scripts/stage-release-firmware.py`。原程序 0.1.292 发布页写的是 R341，比公开标签里的 R326 源码新，以标签为准。

### 第一次同步

第一次同步的做法留作参考。适配最初基于发布标签 `v0.1.265`，而原程序的发布提交不在它的主线上，直接合并会拿一个更早的共同祖先来比较，51 个文件冲突。改用 `v0.1.265` 作合并基准后只剩两个 `.folder.md` 需要手工处理：

```powershell
git merge-tree --write-tree --merge-base=v0.1.265 dev upstream/main
```

以后如果又出现大面积冲突，先确认合并基准是不是上一次同步到的那个上游提交。

需要逐项看的地方：显示与触控驱动、设备协议、分区与 OTA、依赖锁、桌面端的板型识别。

## 依赖锁

组件清单 `firmware/main/idf_component.yml` 与原程序相同，四个目标共用。每类目标有自己的锁文件：

| 锁文件 | 目标 | `dl_fft` / `esp-dl` |
| --- | --- | --- |
| `dependencies.lock`、`dependencies.v3.lock` | Pico | 0.7.0 / 3.3.11 |
| `dependencies.wifi-v1.lock`、`dependencies.wifi-v3.lock` | GY | 0.8.0 / 3.3.15 |

这些版本就是两块板各自实机时用的版本。Pico 的两个锁只比原程序多改了 `manifest_hash` 一行：原程序这两个锁里的哈希与当前清单对不上，组件管理器会把锁当作过期重新求解，把上面的组件升到最新版。把哈希改成当前值后，锁被原样接受。

每次构建后用 `git status` 看锁文件有没有被改动。被改动说明发生了重新求解，产物用的不是锁里的版本，不能当作已验证的固件。不要用在清单里钉版本的办法来固定 Pico 的依赖：清单是共用的，那样会连带把 GY 的依赖降级。

## 构建与测试

四个目标是 `esp32_p4_gy430_v1`、`esp32_p4_gy430_v3`、`esp32_p4_pico430_v1`、`esp32_p4_pico430_v3`。v1 对应芯片修订 1.x，v3 对应 3.x，两者用不同的 ESP-IDF，要放在各自的 PlatformIO 目录里构建，细节见 [PICO430.md](hardware/PICO430.md) 和 [GY430.md](hardware/GY430.md) 的复现一节。

固件标识里带提交号，工作树有未提交改动时会带 `-dirty`。要发布或烧录的镜像应当在干净的提交上构建。

主机测试：

```powershell
python -m pytest firmware/tests/ydp430_fork_guard_test.py firmware/tests/soft_back_test.py firmware/tests/gy430_port_test.py firmware/tests/pico430_port_test.py firmware/tests/p4_input_logic_test.py firmware/tests/ydp430_usb_tools_test.py firmware/tests/ydp430_upstream_check_test.py -q
```

测试用 `cc` 编译真实的固件源码。很多用例带 `-fsanitize=address,undefined`，Windows 上要用 MSYS2 的 clang64（`C:\msys64\clang64\bin` 放进 PATH）。MinGW 的 GCC 没有这两个运行库，会让上千个用例在链接阶段失败，那不是代码问题。
