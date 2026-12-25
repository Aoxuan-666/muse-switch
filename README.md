# Muse Switch

Windows 平台 Meta Muse 桌面端（`Facebook.Muse_8xx8rvfyw5nnt`）多账号快捷切换工具。通过热替换本地登录态实现免退出、免重登的一键切号，界面简洁直观，支持自定义圆形头像。

## 功能特性

- **卡片式账号列表**：以 2 列卡片展示所有账号，自动轮换配色，支持显示自定义圆形头像与当前「使用中」高亮标识。
- **免退出快速切号**：直接切换本地登录态文件，避免每次在 Muse 内手动退出导致令牌失效、需要反复输入密码/验证码。
- **安全进程管理**：切换前先优雅关闭 `Muse.Root.exe`，超时后再仅结束 `Muse.Root.exe`、`Muse.ChromeHost.exe` 及 Muse 专属的 `msedgewebview2.exe` 进程，不误伤其他应用。
- **保留公共配置 & UWP 权限继承**：仅交换账号相关目录/文件，保留 `ChromeBridge`、`install-id.txt`、`node-id.txt` 等公共配置，切换后自动执行 `icacls /reset` 继承 `LocalState` 的 AppContainer 权限。
- **防丢与自动回滚**：未绑定现有登录数据时拒绝直接覆盖；归档或恢复中途失败会自动回滚已移动文件。
- **零强制第三方依赖**：仅依赖 Python 标准库（`tkinter`），仅在显示自定义图片头像时可选安装 `Pillow`。

## 环境要求

- Windows 10 / 11
- 已安装 Meta Muse 桌面端（包名 `Facebook.Muse_8xx8rvfyw5nnt`）
- Python 3.10+（安装时请勾选 **tcl/tk and IDLE**，确保内置 `tkinter` 可用）
- *可选*：[Pillow](https://pypi.org/project/pillow/)（用于加载并裁切自定义圆形头像；未安装时自动显示首字彩色圆形头像）

## 快速开始

### 1. 下载项目

```bash
git clone https://github.com/Aoxuan-666/muse-switch.git
cd muse-switch
```

也可以直接点击仓库页面 **Code → Download ZIP** 解压到任意固定目录（例如 `D:\Program Files\muse-switch`）。

### 2. （可选）安装 Pillow 以支持图片头像

```bash
pip install pillow
```

### 3. 启动程序

- **方式一（推荐）**：双击项目目录中的 `启动Muse切号器.bat`（自动调用 `pythonw` / `pyw`，无黑框窗口）。
- **方式二**：在项目目录打开终端运行：

```bash
pythonw muse_switcher.py
```

### 4. （可选）创建桌面快捷方式

如果不想每次打开文件夹点 `.bat`：

1. 在桌面右键 → **新建 → 快捷方式**。
2. 对象位置填入（将路径改为你的实际路径）：

```text
pythonw "D:\你的路径\muse-switch\muse_switcher.py"
```

3. 命名（例如 `Muse切号器`）并完成。
4. 右键该快捷方式 → **属性 → 更改图标**，选择项目中的 `avatars\app.ico` 即可。

## 使用教程

### 第一步：保存第 1 个账号

打开 Muse 并确保已登录你的第 1 个账号，然后启动 `Muse Switch`：

1. 点击底部 **「保存当前」** 按钮。
2. 输入一个好记的备注名（例如 `账号1` / `主号`）。
3. 列表会出现第 1 张卡片，并自动读取显示当前 Muse ID，标记为 **「使用中」**。

### 第二步：添加第 2、3、4… 个账号

1. 点击 **「+ 新账号」**，输入备注名（例如 `账号2`）。
2. 工具会自动关闭 Muse、将上一个账号完整归档到 `profiles/`，然后以空白登录状态重新启动 Muse。
3. 在新打开的 Muse 窗口中登录第 2 个账号即可（切号器刷新后会自动识别并记录该账号的 Muse ID）。
4. 重复以上步骤录入更多账号（数量不限）。

### 第三步：日常快捷切号

- 直接 **双击** 目标账号卡片；或单击选中后点击 **「▶ 切换并启动」**。
- 工具会自动关闭当前 Muse → 归档当前账号数据 → 恢复目标账号数据并重置权限 → 重新启动 Muse。

### 第四步：重命名与删除

- **重命名**：选中卡片后点击 **「重命名」** 即可修改备注名（若使用了自定义头像，请同步重命名对应的图片文件）。
- **删除**：
  - 删除**非当前**账号：会一并删除该账号在 `profiles/` 中已归档的本地登录数据（不可恢复）。
  - 删除**当前使用中**账号：仅解除槽位绑定，**不会**删除 Muse 正在使用的本地登录文件，防止误删。

## 自定义账号头像

1. 准备任意图片（支持 `.png`、`.jpg`、`.jpeg`、`.webp`）。
2. 将图片放入项目目录下的 `avatars/` 文件夹。
3. 将文件名改为与**账号备注名完全一致**，例如：

```text
avatars/
├── app.ico        # 应用与快捷方式图标（可自行替换）
├── 账号1.png
├── 账号2.jpg
└── Work.webp
```

4. 重启切号器（或修改备注名重新进入）即可看到自动居中裁切后的圆形头像。未放置图片时，程序会自动显示账号名首字的彩色圆形头像。

> 仓库中的 `.gitignore` 已默认忽略 `avatars/` 下除 `app.ico` 外的图片，方便你二次开发或 Fork 时不会误传个人图片。

## 工作原理

Meta Muse 桌面端的账号认证与会话数据保存在：

```text
%LOCALAPPDATA%\Packages\Facebook.Muse_8xx8rvfyw5nnt\LocalState
```

切换账号时，本工具仅对以下 6 个与账号相关的项进行安全搬移，归档保存在本工具同级的 `profiles/` 目录（由 `profiles/state.json` 记录索引）：

- `auth`
- `AuthRollout`
- `HatchEmbedDurableCache`
- `WebView2`
- `WebView2Spaces`
- `embed-preferences.json`

`ChromeBridge`、`install-id.txt`、`node-id.txt`、`shortcuts.json`、`logs` 等公共文件保持原样不动。

## 注意事项与常见问题

- **切勿在 Muse 内点击「退出登录」**：本工具依赖保留本地有效令牌实现免密切换。如果直接在 Muse 应用内点退出登录，服务器端会吊销该令牌，对应账号下次切回时就需要重新登录。
- **不要分享或提交 `profiles/` 目录**：该目录包含你的账号认证令牌、Cookie 与本地缓存，已在 `.gitignore` 中排除。
- **项目放在 `D:` 等非系统盘时切号略慢属正常现象**：由于 `LocalState` 位于 `C:` 盘，跨盘搬移（约 70 MB / 账号）通常需要 1–2 秒；如果放在 `C:` 盘同盘目录则会几乎瞬间完成。
- **切换提示「账号 ID 发生变化」**：如果你曾手动在 Muse 内换号登录，切号器会弹窗提醒确认，防止静默覆盖原槽位记录。
- **运行自检测试**：如需验证文件归档/恢复/回滚逻辑（不会触碰真实的 Muse 进程和数据），可运行：

```bash
python muse_switcher.py --self-test
```

输出 `SELF_TEST_OK` 即表示逻辑正常。
