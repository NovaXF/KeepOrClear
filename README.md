# KeepOrClear · 留删之间

KeepOrClear 是一套用 Python 和 Tkinter 编写的本地图像整理与标注工具。可以浏览照片和截图，按类别、标签及复核状态筛选，比较人工标注和模型预测，并在实验工作台查看训练结果。独立的 Android 相册客户端支持通过 ADB 浏览和下载照片。

## Windows 快速体验

在仓库根目录打开 PowerShell。需要 Python 3.13（含 Tcl/Tk）。

```powershell
python -m venv runtime/.venv
& .\runtime\.venv\Scripts\python.exe -m pip install -r app/requirements.txt
& .\runtime\.venv\Scripts\python.exe app/app.py --demo
```

演示会生成合成图片。要标注自己的数据，可双击「打开数据集标注端.cmd」，导入本地图片，或打开已有的 CSV 清单。可以用下面的命令从图片目录生成清单。

```powershell
& .\runtime\.venv\Scripts\python.exe app/album.py scan 'C:\照片副本' 'app/private/manifest.csv'
& .\runtime\.venv\Scripts\python.exe app/app.py --annotation 'app/private/manifest.csv'
```

已有环境请重新运行上面的依赖安装命令。只打开可信来源的本地清单和模型。清单中的照片路径可以是本地绝对路径或数据集内的相对路径。请先把共享盘上的照片复制到本地，避免使用指向网络位置的目录链接。分享清单前请检查绝对路径和照片元数据。

相册客户端使用「打开相册客户端.cmd」。需要将 Android Platform Tools 的 `adb` 加入 PATH，或把 Platform Tools 放在 `runtime/platform-tools/`，并在手机上启用 USB 调试。

## 模型训练与相册

在标注端打开「模型训练」，在工作台左下角确认成员 ID。先到「训练数据管理」保存并划分方案，再选择「自主训练」创建模型或继承已有权重。在「训练进度」查看训练曲线。选择「交叉复测」可以在同一份测试集上比较不同模型，不会更新权重。发布记录前请检查成员 ID 和备注。

在「训练数据管理」中可从已确认的选图或本地标注 CSV 建立对照集。对照集只用于复测。新建训练方案时，需在「对照集管理」中指定要排除的对照集，才会过滤相同和高度相似的图片。复测记录可能包含对照集名称，分享前请检查。已有方案不会自动重新划分。

相册客户端支持按类别和标签筛选、手动标记、切换主题和读取照片元数据。拍摄时间、GPS、相机信息及自定义地点可能保存在本机 `app/private/album-client/` 下。不要公开该目录。导出数据集前请检查照片和标注中的个人信息。

## 目录和实验依赖

- `app/` 包含界面、标注流程、手机相册、模型训练、实验工作台和测试。`app/train.py --help` 列出训练、评估和预测命令。
- `work/night-tenclass-20261203/scripts/` 包含旧版十分类团队训练所调用的源码。复跑旧实验需要自备本地数据、参考清单及基线权重。
- `app/setup_team.ps1` 安装 OCR 附加依赖并下载公开的 SigLIP 编码器。依赖特定权重的功能需要在本地准备对应文件。标注和合成演示可以直接体验。

仓库包含源码、运行入口、测试和旧版基线的汇总指标。原图、CSV 标注、OCR 结果、私有实验档案、缓存和未共享的模型权重保存在本地。移动数据集时，将清单和图片放在同一目录树下，保留清单中的相对路径。

## 测试

```powershell
& .\runtime\.venv\Scripts\python.exe -m unittest discover -s app
```

## 团队权重

仓库公开提供 T09 和 T10 十三分类权重。拉取仓库后，标注端按内容指纹识别根目录下的 `team-weights/`。推理还需要本机的 SigLIP 和相应 OCR 依赖。

打开「模型训练 → 权重管理」，点击「同步团队权重」可单独下载缺失的权重。共享新模型时，先选择本机训练的权重，再点「共享到 GitHub」确认。仅提交选定的 .pt、模型名、成员 ID 和日期，训练记录需另行检查与共享。接收方请先确认仓库和贡献者可信。

使用 Git 和本机 GitHub 登录，需要 main 分支写权限才能共享。公开文件对所有人可见，也会保留在 Git 历史中。同步不会删除本机文件。移除本机副本会移到 private/lab/removed，收藏、已有子模型和仓库原件受保护。
