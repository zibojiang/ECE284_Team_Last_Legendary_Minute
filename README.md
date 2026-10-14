
## ECE 284 Final Project

**Team:** Last Legendary Minute

#### Project Goals

## 1. VGG16 4-bit quantization-aware training
## 2. 8×8 systolic array accelerator
## 3. RTL verification
## 4. FPGA implementation using Quartus Prime

#### Collaboration

## All new features should be developed on separate branches and merged into `main` through Pull Requests.

##### 1. Clone the Repository（首次下载仓库）

## 在终端中执行：

## ```powershell
## git clone https://github.com/zibojiang/ECE284_Team_Last_Legendary_Minute.git
## ```

##### 2. Create a Branch（创建新分支）

## 先切换到 main 并更新：

## ```powershell
## git switch main
## git pull --ff-only origin main
## ```

## 然后为新任务创建一个分支：

## ```powershell
## git switch -c feat/my-task
## ```

##### 3. Commit Changes（提交修改）

## 完成修改后，检查并暂存需要提交的文件：

## ```powershell
## git status
## git add README.md
## git commit -m "docs: update README"
## ```

## 注意：上述 README.md 仅为示例，请替换成实际修改的文件。

##### 4. Push Branch（上传分支）

## ```powershell
## git push -u origin feat/my-task
## ```

##### 5. Create a Pull Request

## 1. 打开 GitHub 仓库。
## 2. 点击 **Pull requests → New pull request**。
## 3. 选择 `base: main` 和 `compare: feat/my-task`。
## 4. 点击 **Create pull request**。
## 5. 请另一位组员审核修改后再合并。

##### 6. Update Local Main（同步最新代码）

## Pull Request 合并后：

## ```powershell
## git switch main
## git pull --ff-only origin main
## ```

#### Team Rules

## - Do not push untested features directly to `main`.
## - Keep one branch per task.
## - Explain changes and verification results in Pull Requests.
## - Do not commit passwords, datasets, or large temporary build files.
