# Common issues

## 问题条目字段模板

### Metadata

- scope: `project`
- status: `unverified`
- tags: `common-issue`, `diagnosis`, `verification`
- keywords: `症状`, `证据`, `处理方式`
- aliases: `故障表现`
- symptoms: `用户可观察到的错误或异常行为`
- modules: `relative/module`
- task_type: `bugfix`
- source_paths: `relative/path.md`
- evidence: 待读取文件、日志或测试确认的证据。
- verification: 可复现命令或目标回归测试。
- expires_when: 根因、接口、依赖或处理方式发生变化时。

## Windows 外层短超时误判集成测试挂死

### Metadata

- scope: `project`
- status: `verified`
- tags: `common-issue`, `windows`, `unittest`, `git`
- keywords: `timeout`, `残留进程`, `git.exe`, `python.exe`
- modules: `tools/test_runner.py`, `ai_merge_platform/verify/worktree.py`, `tests/integration`
- task_type: `debugging`, `verification`
- source_paths: `tools/test_runner.py`; `ai_merge_platform/verify/worktree.py`; `tests/integration`
- evidence: 2026-07-25 原始完整 integration 实际通过 47/47，耗时 236.155 秒；统一 runner 的完整 `verify` 再次通过 unit 108/108、bundle 18/18、integration 47/47，退出码 0，总耗时 366.3 秒。此前 60/120 秒外层超时不足以覆盖正常执行时间，包装器退出后曾观察到对应子进程。
- verification: 运行 `py -3.12 tools\test_runner.py verify`；结束后用 `Get-CimInstance Win32_Process` 按精确命令行核对无残留。
- expires_when: 子进程超时/清理实现或 Windows Git 运行环境变化时。

统一 runner 为 unit 设置 120 秒、bundle/integration 各设置 600 秒，并在超时或中断时终止本轮精确进程树。worktree Git 调用另有 30 秒内部 timeout，并设置 `GIT_TERMINAL_PROMPT=0` 防止交互等待。

处理残留时不要按进程名批量终止 Python/Git；必须先核对 PID、父 PID、创建时间和命令行，只处理本轮测试进程。若未来套件正常耗时超过 600 秒，应先定位慢测试，再显式评审预算变化，不能直接移除 timeout。
