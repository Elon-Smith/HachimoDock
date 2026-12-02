# ESP32-P4-Pico + YDP430BT009-V1 固件

本适配沿用 HachimoDock v0.1.265 / R313 及 GY430 后续显示、触控修复，基线提交为 `4e24d7be70b9`。专用固件版本为 `0.7.124-p4-r313-pico430`。

## 使用范围

- 微雪 ESP32-P4-Pico，32 MB Flash / 32 MB PSRAM。
- YDP430BT009-V1，ST7102 显示、ST7123 触控，原厂转接板。
- 沿用之前的 150 mm 树莓派 5 DSI 显示排线（22-pin 转 15-pin）。
- 屏幕横放为 800×480，原有 640×480 界面居中，左右各 80 像素黑边。
- 全部 16 段原画质默认动画、27 个出厂组件及中文字库直接保存在 Flash；无需 TF 卡准备资源。
- Pico 没有板载 C6，无 Wi-Fi / 蓝牙功能；与电脑通过 USB 串口连接。
- 转接板背光 J2 留空，背光常亮。此配置不驱动原底板的背光、LCD reset 和 touch reset GPIO。

## 实机状态

2026-12-02 在一块 Pico（芯片修订 v3.2）上完整烧录了 v3 镜像，SHA-256 为 `fc6b27e4b574289f1951c663267ab845da67c55824b83dcfc5406cc9f6c436d2`，对应提交 `ec9a4ac`，标签 `pico430-verified-20261202`。

| 项目 | 结果 |
| --- | --- |
| 亮屏 | 通过。ST7102，两条 DSI 通道，820 Mbit/s |
| 触控通信 | 通过。ST7123 就绪，地址 0x55，采样期间轮询错误为 0 |
| 短时运行 | 通过。约 80 秒内 bootCount 保持 1，faultResetCount 为 0 |
| 内置组件 | 27 个清单完整 |
| 触控九点精度、长时间运行、音频、OTA、桌面端全流程 | 未验收 |
| v1 镜像（芯片修订 1.x） | 未实机验证 |

本板没有接按键扩展板，页面返回使用 [触屏返回键](SOFT_BACK.md)。

同一块屏和同一根排线接在 GY 板上不能工作，记录见 [GY430 说明](GY430.md#接屏故障记录)。插拔排线必须断电。

屏幕规格书中的触控 I/O 典型 1.8 V 与转接板 3.3 V 上拉存在尚未解决的资料冲突。本板短时实测正常，不能代替该批模组厂商的确认或等效电气资料。

## Windows 烧录步骤

1. 解压 `PICO430-Windows-Flash.zip` 到普通本地目录。
2. Pico 单独连接 USB-C 数据线，关闭占用该端口的串口监视器与桌面客户端。
3. 运行 `开始烧录.cmd`，选择这块板对应的 COM 端口，核对丝印后输入 `PICO430`。
4. 程序校验两份镜像 SHA-256，读取芯片修订与 Flash 容量，匹配 v1 或 v3 镜像。完整写入后验证全部 32 MiB 的 MD5，再复位。
5. 首次完整烧录会覆盖这块板的设置、组件和自定义形象。重要数据应在首次烧录前另行备份。

`仅检查文件.cmd` 完全离线；`仅查看芯片.cmd` 进入下载模式读取芯片信息，然后复位，不写 Flash。若无法自动进入下载模式，按住 BOOT，按一下 RST，再松开 BOOT 后重试。未出现 COM 口时检查数据线和 [沁恒 CH343 驱动](https://www.wch.cn/downloads/CH343CDC_EXE.html)。

烧录器不能通过芯片型号自动区分 Pico 与其他 ESP32-P4 板，必须人工核对 Pico 丝印。不要把 GY430、普通 Pico 的其他屏幕固件或单个应用 bin 当成本包完整镜像。

## 接口核对

按 [微雪官方 Pico 原理图](https://www.waveshare.net/w/upload/d/d1/ESP32-P4-Pico-datasheet.pdf) 的 J2 编号：

| 信号 | Pico J2 | 固件配置 |
| --- | --- | --- |
| 3.3 V | 1 | 板载供电 |
| 触控 SDA / SCL | 2 / 3 | GPIO7 / GPIO8，ST7123 地址 0x55 |
| DSI CLK+ / CLK- | 14 / 15 | 芯片专用 DSI |
| DSI D1+ / D1- | 17 / 18 | 第二数据通道 |
| DSI D0+ / D0- | 20 / 21 | 第一数据通道 |
| GND | 4、7、10、13、16、19、22 | 地 |

这是树莓派 22 针 DSI 接口的反向编号，GY 板 U9 的原理图针序与此相同。本表在 2026-12-02 之前把三对差分线和地线各写错了一位，以现在的表为准。

原理图连接器编号与排线商家图纸的视角可能相反，不能只按同一个数字对接。卖家提供过一张标题为 CAM 的线序图，那是摄像头排线的定义，与转接板需要的 DSI 定义不符。实物排线在本板上能出画面，说明它是 DSI 线序，该图不适用于这根线。屏幕接 DSI，不能接 CSI。

显示使用供应商初始化序列，双通道 820 Mbit/s；H 后肩/同步/前肩 40/2/40，V 10/2/310；像素时钟传入 ESP-IDF 整数参数 37 MHz。实际刷新率待实测。

## 存储和升级

采用项目原有 32 MiB 分区表：OTA A/B 各 3 MiB，SPIFFS 8.875 MiB，两份形象槽各 8.5 MiB。专用 project name 为 `pet_p4_pico430_runtime`，普通官方固件的 project name 不匹配，因此设备会拒绝将其作为本固件的 OTA 更新。日常 USB 协议保持 Pico；桌面端仍需实机验证。此交付未重建桌面客户端，也未开放标准客户端的专用固件自动升级。

## 复现

PlatformIO Core 6.1.19；v1 使用平台 55.03.32 / ESP-IDF 5.5.1，v3 使用 55.03.38-1 / ESP-IDF 5.5.4。Windows 设置 `PYTHONUTF8=1`，`WAMR_ROOT` 使用正斜杠路径并指向提交 `47c7c85ac21f240a878026af603e032065d183fb` 的源码。两个版本使用独立的源码暂存目录、PlatformIO core 和构建输出目录。PlatformIO 切换 core 会清理默认构建目录，不能将尚未归档的两套镜像放在同一个 `.pio/build` 下切换工具链。

目标定义在 `firmware/boards/ydp430.ini`，代码结构见 [适配结构与上游同步](../PORTING.md)。

```powershell
python -m platformio run -d firmware -e esp32_p4_pico430_v1
python -m platformio run -d firmware -e esp32_p4_pico430_v3
python firmware/tools/build_factory_image.py --project-dir firmware --build-dir firmware/.pio/build/esp32_p4_pico430_v1
python firmware/tools/build_factory_image.py --project-dir firmware --build-dir firmware/.pio/build/esp32_p4_pico430_v3
```

完整出厂镜像名为 `pet-manager-p4-factory.bin`，起始地址 `0x0`；应用镜像 `firmware.bin` 仅用于对应专用配置的升级。构建日志、镜像校验、预算和未完成的硬件验收记录随交付保留。

本次源码位于 `D:\HachiBuild\pico430`，v1 暂存编译位于 `D:\HachiBuild\pico430-v1`。v3 平台安装器在首次安装后仍回写工具元数据包，导致重复安装；本地缓存中的 `platform.py` 在 `_install_with_idf_tools()` 的 `pm.install(tl_path)` 后添加 `self.packages[tool_name]["version"] = paths['tool_path']`，保留已安装的工具路径。此调整只影响主机工具安装流程，不修改 ESP-IDF 或交叉编译器。

主机验证范围包含供应商显示命令、800 行触控边界、黑边手势、逐像素旋转、完整资源镜像及刷机版本选择。原有 ST7123 轮询模拟测试使用 `setjmp/longjmp`，在此 Windows 环境退出 `0xC0000028`，未计为通过；未改动的 GY 基线也出现相同退出码。专用 Pico 触控驱动测试单独验证 480×800 识别、799 行坐标及越界拒绝。
