# 工作日志

一个离线的个人工作记录。记每天做了什么，把同一件事的记录串起来，周五导出一份周报。

没有账号，不联网，数据是普通的 Markdown 文件，放在你自己的磁盘上。整个文件夹拷走就是一次备份，也可以直接丢进 git。

![工作日志界面](screenshot.png)

## 启动

Windows 双击 [Start.bat](Start.bat)。它会找一个 Python 解释器，按这个顺序：

1. 项目里的 `python\python.exe`。没有 Python 的电脑，把官方的 Windows embeddable 包解压到 `python\` 即可，不用安装。
2. 系统里已安装的 Python 3。

然后自动打开浏览器，地址是 `http://127.0.0.1:8765/`，只监听本机。

Mac 和 Linux 上，装了 Python 3.9 以上直接运行：

```bash
python3 app.py
```

只用到标准库，没有依赖要装。

## 怎么用

- **工作记录**：一天写几条，回车换行，可以贴截图。`#标签` 会自动归类。
- **事项**：一件跨越多天的事。建一个事项，写几个关键词，记录里出现这些词就自动归到它下面，按时间倒序看完整经过。关键词存在 `data/config.json`，不改日志原文。
- **周报**：选日期范围生成。先按事项分组，把带结论和实测数字的句子提到前面，再附上按天的明细。可以复制后直接粘贴，也会存到 `reports/`。
- **笔记本**：给需要展开写的结论留一篇长文，所见即所得，自动保存，文件是 Markdown。

## 数据存在哪

| 路径 | 内容 |
|---|---|
| `data/YYYY-MM-DD.md` | 一天的工作记录 |
| `data/files/` | 截图和附件 |
| `data/config.json` | 设置、事项和关键词 |
| `notes/` | 笔记本 |
| `reports/` | 导出的周报 |

这些目录都在 [.gitignore](.gitignore) 里，不会被提交。

写入是先写临时文件再替换，拔盘或断电不会留下写了一半的文件。

## 第三方

`vendor/` 里的编辑器是 [Toast UI Editor](https://github.com/nhn/tui.editor) 3.2.2，MIT 许可，文件随仓库一起提供，打开时不需要联网。

## English

An offline personal work journal. Write what you did each day, group the same
topic across days, and export a weekly report on Friday.

No account, no network, no database. Everything is a plain Markdown file on
your own disk, so copying the folder is a backup and the files diff cleanly in
git.

```bash
git clone https://github.com/chenchentwo123-byte/worklog.git
cd worklog
python3 app.py
```

Then open http://127.0.0.1:8765/ . Python 3.9 or newer, standard library only.
On Windows, double-click `Start.bat`; if you have no Python, unzip the official
embeddable package into `python/`.

Your notes never leave the machine. `data/`, `notes/` and `reports/` are
gitignored.

Licensed under the [MIT License](LICENSE). The team edition, for a shared
journal on a local network, is a separate project:
[team-server](https://github.com/chenchentwo123-byte/team-server).
