# 外部工具与数据

[首页](README.md) · [English](#english)

SimpleCAM 的项目代码采用 [Apache-2.0](LICENSE)。外部组件、资料及设备名称保留各自的许可和使用条件。包内不含 CAD 或 CAE 应用、切片器、Python 解释器、第三方二进制轮子、厂商工程或账户凭据。

- [几何依赖](skills/simplecam/requirements.txt)列出直接依赖与兼容版本。安装器通过 pip 或本地 wheel 目录安装。传递依赖信息保存在安装环境的包元数据中。
- 连接 SimpleCADAPI、SolidCraft 或 text-to-cad 需本机已有相应工具。SimpleCAE、切片证据按需接入。外部工具可能需要服务、组件下载、许可或账号。使用前请确认其数据处理方式。
- [设备目录](skills/simplecam/assets/bambu.json)保留设备参数及资料出处。[连接件目录](skills/simplecam/assets/joining.json)的 `sources` 列出 ISO 273、Tissenbach、ruthex RX 和 MLC 的 ISO 286 参考数据出处。[规则目录](skills/simplecam/assets/rules.json)区分试算、设备条件、几何检查与外部测量。设计时请核对原始规格和实际批次。
- HTML 视图为自包含文件，可能嵌入模型、尺寸、项目标识和设备信息。工单、日志与工作目录可能含本机路径。分享前请检查内容。

## English

[Home](README.en.md)

SimpleCAM project code uses [Apache-2.0](LICENSE). External components and data retain their respective terms. The download excludes CAD and CAE applications, slicers, Python itself, binary wheels, vendor projects and account credentials.

- The [geometry requirements](skills/simplecam/requirements.txt) list direct dependencies. The installer uses pip with an index or local wheels. Installed package metadata identifies transitive dependencies.
- Optional integrations use your own SimpleCADAPI, SolidCraft or text-to-cad installation. Supply SimpleCAE results and slicing evidence as needed. Check external tools for their data handling, account, download and licensing requirements.
- See the [printer catalog](skills/simplecam/assets/bambu.json) for device sources. The `sources` in the [hardware catalog](skills/simplecam/assets/joining.json) cover ISO 273, Tissenbach, ruthex RX and MLC tables for ISO 286. The [rule catalog](skills/simplecam/assets/rules.json) distinguishes estimates from checks and measurements. Confirm dimensions against the relevant specifications and actual stock.
- Offline HTML may embed models, dimensions, project labels and machine details. Job files, logs and working folders can include local paths. Review files before sharing.
