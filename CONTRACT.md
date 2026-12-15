# ModMaster 模块协作契约（v1）

项目根：`D:\GenshinPS\ModMaster`；Python：`D:\GenshinPS\tools\venv\Scripts\python.exe`（3.11，纯标准库，不新增第三方依赖；tkinterdnd2 例外，仅 dnd.py 可用并必须降级）。
目标：原神 7.2 + GIMI 3DMigoto 的 mod 一键修复/导入桌面应用。只依赖项目内 `vendor/`（已放好 `vendor/gifix/GIFixVersion72.py` 与 `vendor/orfix/`），不依赖 `D:\GenshinPS\tools` 下的旧工具或 `mods-inbox`（两者可能被用户移动/删除）。

## 已提供的基础模块（lead 维护，先读再用，不要改）
- `modmaster/config.py`：路径常量（`APP_ROOT/MODS_DIR/GIMI_DIR/GAME_EXE/LAUNCH_SCRIPT/BACKUP_ROOT/WORK_DIR/REPORT_DIR/GIFIX_SCRIPT/ORFIX_MAIN/PYTHON_EXE`）与 `ensure_dirs()`。
- `modmaster/models.py`：`Action(kind, rule, title, detail="", files=[], severity="fix", applied=False, error="")`；`ImportResult`。
- `modmaster/fsutil.py`：`read_text/write_text`（自动 UTF-8/GBK 保留编码）、`backup_files(mod_root, backup_dir, rel_paths)`（修改前备份）、`restore_backup`、`rel_to`、`same_file_content`。
- `modmaster/inifile.py`：`read_ini(path)->IniFile`（`lines`、`sections`、`section(name)`、`to_text()`、`save()` 保留原编码）、`parse_sections`、`get_kv`、`is_disabled_name`、`is_comment`、`split_lines/join_lines`。
- `modmaster/scanner.py`：`iter_active_inis(root)`（活动 INI）、`iter_all_inis`、`iter_disabled_inis`、`has_active_ini`、`walk_files`、`quick_stats`、`list_mod_dirs`、`find_mod_root`、`is_disabled_rel`。
- `modmaster/pipeline.py`（lead 写）：`analyze(mod_root)` / `repair(mod_root, ...)` / `rollback(...)` / `import_source(...)`，会调用下列模块。

## 修复模块统一接口（每个模块都必须实现，纯函数 + 就地修改）
```python
def plan(mod_root: Path) -> list[Action]      # 只读，不写任何文件；只返回真实发现（无问题返回 []）
def apply(mod_root: Path, backup_dir: Path) -> list[Action]  # 就地修复；改任何文件前先 fsutil.backup_files(...)；返回 applied=True 的 Action（失败项 applied=False, error=...）
```
- `mod_root` 是单个 mod 根目录（如 `D:\GenshinPS\GIMI\Mods\Cyno_TS`，或导入流程的临时解压目录）。
- `backup_dir` 是本次修复专属的备份空目录；`apply` 必须把**每个**将被修改的文件（相对 mod_root 路径）先备份进去（`fsutil.backup_files(mod_root, backup_dir, rels)`）。
- 只处理**活动** INI（`scanner.iter_active_inis`）；不得改写 DISABLED/备份文件，不得删除用户文件，不得写 mod 目录之外（临时文件用后即删；ORFix 除外，见 orfix_bridge）。
- `files` 用相对 mod_root 的 posix 路径；`detail` 写清“改了什么/为什么/风险”，中文、简洁可展示。
- 过程中任何异常不要抛出到调用方：捕获后转成 `Action(severity="warn", error=...)` 或记录；顶层 `plan/apply` 保证不崩。
- 每个模块自带 `tests/test_<module>.py`（用 `tempfile` 自造 fixture + 从真实 mod 复制的小样本；不修改 `D:\GenshinPS\GIMI\Mods` 下的真实 mod！可复制到 `ModMaster\work\` 下测试后删除）。

## 各模块职责
- `hashfix.py`（A）：旧 mod 哈希修复到 7.2。研究 `vendor/gifix/GIFixVersion72.py`（约 5000 行，AGMG；`-df`=全部映射；表：`old_vs_new_72`、`old_vs_new`(4.4-4.7)、`old_vs_new_54`、`oldvsnew_41`、`oldvsnew_43`、`remaps`/`alljson_41`；4.1 角色还要改 blend .buf 顶点组索引 `apply_remap`）。要求：plan 只读快速（文本层面检测将被替换的旧哈希，含文件/old→new 计数）；apply 做文本哈希替换，遇到 4.1 角色按 GIFix 逻辑重映射对应 blend 文件（只改必要的 .buf，修改前必须备份）；未知哈希不要乱改（可给 warn）；幂等（重复 apply 无变化）；处理编码（GBK/UTF-8）与大小写；跳过 DISABLED/备份；把 GIFix 的异常/不适用情况优雅降级为 warn。不得修改 `vendor/`。可以 import vendor 脚本取表/纯函数；如走 subprocess 需隔离临时目录且 cwd 含 "Mods" 字样、传 stdin 换行、超时，产出 diff 后用我们自己的写入/备份。
- `structure.py`（B）：撕裂结构修复。移植 `D:\GenshinPS\tools\gimi_mod_doctor.py` 的 VertexLimitRaise 逻辑到项目内（**不 import 旧工具**）：扫描活动 INI 中 `TextureOverride*VertexLimitRaise`/`Resource*Position`，由 Position 的 `size` 或 `stride`/文件大小算顶点数，补齐/修正 `override_vertex_count`、`override_byte_stride`；跳过 BufferValues 与 DISABLED；同时检查明显结构问题（如 Position/Blend/Texcoord 缺失 Resource、stride 异常、IB 与 draw 明显不一致）以 warn 形式提示（不误报）。幂等。
- `inifixes.py`（B）：INI 智能编辑（防变绿/防冲突/去旧法）。至少包括：
  1. 贴图槽位规范化（防变绿）：识别旧版绑定（如 `ps-t0 = ...Diffuse`、`ps-t1 = ...NormalMap`、`ps-t2` 缺失等）与缺少 `run = CommandList\global\ORFix\ORFix` 的材质组；按 7.2 约定（ps-t0=NormalMap，ps-t1=Diffuse，ps-t2=LightMap）重排/补 `run = CommandList\global\ORFix\ORFix`（仅当资源存在、语义可判定时自动改，不确定给 warn；缺少 NormalMap 资源时给出 warn 交给 `orfix_bridge` 的 normal 流程生成平法线，或自行生成最小平法线 DDS——与 orfix_bridge 二选一，避免重复；在本模块里只做 INI 层修复并标注“需 ORFix/平法线”）。先研究 `Cyno_TS\merged.ini`（已修好的 7.2 范本）与 `mods-inbox\*.zip` 里的旧 mod（如 `keqing_radiant_melody.zip`、`Ayaka_Snowflakes_Grace_2026-11-18.zip`、`NahidaRedesign_v2_pale_2026-12-10.zip`、`cyno_miju_720999.zip`）真实写法。
  2. 同 mod 多活动 INI 冲突：多个活动 INI 覆盖同一 hash/同一角色（如同一 mod 里 merged.ini 与子目录 ini 都启用）→ 给出 Action 并自动把多余的活动 INI 改名为 `DISABLED_<原名>`（保留原文件，报告里列明）；同文件重复 section（同名 `[TextureOverride...]`/`[CommandList...]` 出现多次）→ warn 或安全去重（谨慎，默认只 warn，除非能确定完全重复）。
  3. 旧 AGMG 写法（如旧 `ShaderRegex`、AGMG3Shader 引用、旧版 `ps-t0` 约定、老式 `hash` 行格式）识别：能安全规范化的规范化，不能的 warn；不要盲目删 shader 行。
  4. 其他高价值确定性修复（如 `match_first_index` 明显缺失不猜；BOM 在 section 前等）。
- `orfix_bridge.py`（C）：ORFix / 材质“变绿”修复桥。调用 `vendor/orfix/main.py preview|normal|rollback <mod_root>`（`PYTHON_EXE`，cwd 任意；stdout 是 GBK，JSON 报告 UTF-8；`preview` 会写 `ORFixRepair_*_preview.log` 到 mod 目录——可接受但 apply 后尽量清理由我们触发的 preview 日志；`normal` 自动在 mod 内生成 `.bak`、`ORFixRepair_*_normal.json/log`，支持 `rollback`）。参考 `D:\GenshinPS\tools\gimi_smart_fixer.py` 的 `run_orfix` 解析逻辑与 `D:\GenshinPS\GIMI\Mods\Cyno_TS\ORFixRepair_*_normal.json` 结构。要求：`plan()` 用 `preview` 产出 Action（把将修复的规则/文件/变更摘要转成中文 Action，`rule="ORFIX-<rule_id>"`）；`apply()` **先备份所有活动 INI 到 backup_dir**（因为 ORFix 可能改多个），再跑 `normal`；解析 JSON 的 `summary/modified/changes/errors/warnings/records`，成功项 applied=True；错误转 warn；`rollback(mod_root)` 调 ORFix `rollback`（如需 `--merge-latest` 参考引擎实现）并返回结构；超时（默认 180s）与解码异常处理；不崩溃。另：若 mod 有“缺 NormalMap 但有 Diffuse”等 ORFix 不会生成平法线的情况，调研 ORFix 是否已覆盖；若否，在 `orfix_bridge` 里实现生成最小合法平法线 DDS（如 4x4 或 1x1 `DDS` 未压缩 RGBA，像素 (128,128,255,255)），由 `inifixes`/pipeline 调用——与 B 协调：B 只标 warn + 资源建议，C 实现 `ensure_flat_normal(...)` 并在 apply 里调用（可选，先看 ORFix 行为再定）。
- `importer.py` + `game.py` + `dnd.py`（D）：
  - `importer.py`：`extract(source, work_dir) -> Path`（zip 内置；7z/rar 若系统无工具可用 `tar`? 不行则报清晰错误并提示装 7-Zip 或改用 zip；不得静默失败）；`get_source_roots(extracted) -> list[Path]`（一个压缩包可能含多个 mod：找所有“含活动 INI 的目录”中互不嵌套的最浅目录；跳过 `__MACOSX`、`._*`）；`install_mod(src_mod_root, mods_dir, name=None, conflict="ask")`（把 mod 安装到 `Mods\<name>`：同名已存在时按 conflict 处理："replace"→旧目录先移到 `Mods\_backups\<name>_<ts>` 再放入；"skip"→跳过；返回值含 installed path 与 backup）；`set_enabled(mod_root, enabled)`（禁用：把全部活动 INI 前缀 `DISABLED`（保留子目录结构；记录清单到 `.enabled_manifest.json` 便于恢复）；启用：按清单恢复；无清单则把 `DISABLED` 前缀去掉并排除备份文件）；`list_installed(mods_dir)`（返回 name, path, active_ini 数, 大小）。注意 zip 中文文件名编码（cp437→gbk 兜底）；zip-slip 防护；解压到 `work/import/<ts>/`。
  - `game.py`：`is_game_running()`（GenshinImpact 进程）；`is_loader_running()`；`launch_game()`（调 `config.LAUNCH_SCRIPT`：`powershell -NoProfile -ExecutionPolicy Bypass -File ...`，返回 (ok, message)，游戏已运行时给出友好提示）；`send_reload_key()`（向标题含“原神”的窗口发 F10：优先 `ctypes` `PostMessage`/`SendInput` 后台方式，失败给清晰提示；不崩溃；若游戏未运行返回 False/提示）；`status()` 汇总。不要提权、不要杀进程。
  - `dnd.py`：`enable_dnd(widget, callback) -> bool`：优先 `tkinterdnd2`（可 pip 安装到 venv；若不可用则尝试 ctypes `DragAcceptFiles`+`WM_DROPFILES` 子类化原生窗口；都失败返回 False 由 UI 降级为“点击选择文件”）；回调参数为拖入路径列表。测试：无头环境至少验证 import 不崩、降级路径返回 False。
- `app.py` + `pipeline.py`（lead）：GUI/流水线/报告/回滚，最后集成。

## 测试与交付
- 运行：`& 'D:\GenshinPS\tools\venv\Scripts\python.exe' -m pytest tests -q`（如无 pytest，用 `unittest` 或直接 `python tests\test_x.py`；venv 里可能没有 pytest，先检查，尽量用标准库 `unittest` 写测试以便直接运行）。
- 只返回：修改/新增的文件清单、测试结果（命令+通过数）、关键设计/风险、未解决项。省略寒暄与过程叙述。**不要修改其他成员的文件**（只写自己负责的模块 + 自己的测试文件）。
