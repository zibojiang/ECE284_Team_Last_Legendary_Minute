# Git / GitHub Workflow for This Project

The user has created the private GitHub repository [CreamPumpkinCat/ece284-final-project](https://github.com/CreamPumpkinCat/ece284-final-project) to preserve future versions of this project. Commands in this guide are step-by-step instructions, not evidence that they have been executed. See the root [README](../../README.md) and [CHANGELOG](../../CHANGELOG.md) for actual progress.

Current setup on the original Mac: the first project commit, merge, and upload are complete. Branch `main` tracks `origin/main` at `https://github.com/CreamPumpkinCat/ece284-final-project.git`. GitHub CLI (`gh`) is installed and authenticated as `CreamPumpkinCat`. The local author is `CreamPumpkinCat <163966003+CreamPumpkinCat@users.noreply.github.com>`, and repository-local credential-helper settings are configured. Authenticated inspection confirmed private visibility and push permission. The initial uploaded snapshot contained 188 files; later implementation commits add to that history. Use step 7 for everyday work and step 9 for a new server, rather than repeating the initial setup.

## 1. Understand How Files Become Backups

- **Git** manages versions on your computer; **GitHub** hosts the remote repository uploaded over the network.
- `git status` shows changes and staging status; `git diff` shows unstaged changes to tracked files.
- `git add` places a file's currently saved contents in the staging area, selecting them for the next commit. If you edit the file again, run `add` again.
- `git diff --cached` shows what will be committed; `git commit` saves the staging area as a local version.
- `git push` uploads local commits to the remote; `git log` shows existing commit history.

Saving files in the editor, staging, committing, and uploading are separate steps. `commit` does not upload automatically. The first upload cannot recover earlier intermediate versions that were never committed or contents that remain unsaved in the editor.

Run all subsequent terminal commands from the project root:

```bash
cd /Users/chandler/Documents/UCSD/ECE_284/final_project
git status
```

After a successful commit and push, `git status` should show `main` up to date with `origin/main` and a clean working tree, unless you have since changed files. Do not run operations intended for the root project repository from inside `references/`.

## 2. Browser Repository Creation: Completed

The user completed this step and supplied [https://github.com/CreamPumpkinCat/ece284-final-project](https://github.com/CreamPumpkinCat/ece284-final-project) as the private repository. Do not create another repository. Before upload, authenticated inspection found an `Initial commit`, `4da8ae59452c7ed0e1f6d0b926c7b728103ac97c`, containing only `.gitattributes` (66 bytes). That commit and file were preserved by the completed merge in step 6. The original creation recommendations below are retained for reference; they do not describe the current remote:

1. Open [GitHub's new repository page](https://github.com/new) and select `CreamPumpkinCat` as the Owner.
2. Set Repository name to `ece284-final-project`.
3. Choose **Private** for Visibility.
4. Do not add a README, select a `.gitignore` template, or add a license. Keep the remote repository empty.
5. Click **Create repository**, select HTTPS in Quick setup, and copy the repository URL for later use.

The local project already had a README and ignore rules. The remote's existing `.gitattributes` and history were merged before the first project upload. For the general empty-repository workflow, see [GitHub: adding locally hosted code](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github).

## 3. Commit Author: Configured

The author name is set to `CreamPumpkinCat`, and the email is set to the exact GitHub-provided address supplied by the user: `163966003+CreamPumpkinCat@users.noreply.github.com`. The commands below record the completed repository-local configuration and show how to inspect it; they do not need to be repeated. The address can be checked under [GitHub Settings → Emails](https://github.com/settings/emails).

```bash
git config --local user.name "CreamPumpkinCat"
git config --local user.email "163966003+CreamPumpkinCat@users.noreply.github.com"
git config --local --get user.name
git config --local --get user.email
```

`--local` changes settings only for this repository. The author identity labels commits and does not authenticate you. Using the GitHub-provided address also keeps your personal email out of commits. Do not guess your `noreply` address. See [GitHub: setting your commit email address](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address).

## 4. Terminal Authentication: Completed

Being signed in through the browser does not authorize your terminal. GitHub's HTTPS Git operations do not accept account passwords; use GitHub CLI, a credential manager, or an access token. This project has completed browser authorization through `gh` as `CreamPumpkinCat`. See [GitHub: command-line authentication](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github#authenticating-with-the-command-line).

GitHub CLI 2.103.2 has been installed and checked with `gh --version`. The Homebrew command below records the installation method; it does not need to be repeated. See [Homebrew's gh installation instructions](https://formulae.brew.sh/formula/gh):

```bash
brew install gh
```

Browser device authorization succeeded as `CreamPumpkinCat`. The command below records how it was started; a new login is not needed:

```bash
gh auth login --hostname github.com --git-protocol https --web
```

During login, this setup selected No when asked whether to configure Git credentials; the helper was configured locally instead. Inspect the current authenticated account with:

```bash
gh auth status --hostname github.com
```

The following repository-local settings are already configured. They reset the inherited helper list for this GitHub context and use this Mac's `gh` binary. These commands are shown for reference and do not need to be repeated:

```bash
git config --local credential.https://github.com.helper ''
git config --local --add credential.https://github.com.helper '!/opt/homebrew/bin/gh auth git-credential'
```

`gh auth login` authenticates the account; the helper lets Git obtain credentials from `gh`. These settings do not change global Git configuration. See the official [gh auth login](https://cli.github.com/manual/gh_auth_login) and [Git credential-helper documentation](https://git-scm.com/docs/gitcredentials).

## 5. First Local Project Commit: Completed

The initial project snapshot was saved as `3c99db1` (`Initialize ECE284 final project`). The commands below document the initial procedure; do not create another initialization commit merely to follow this guide.

Initial staging is handled by the current preparation workflow. Relevant files from the three course reference repositories are included as ordinary file snapshots. Their existing nested `.git` directories stay in place, and their histories are not merged into this project. Do not delete or move them:

- `references/ece284fa26/.git`
- `references/homework3/ece284fa26/.git`
- `references/homework4/ece284fa26/.git`

Afterward, use the usual `git add .` from the root to update project files that have already been included. Before the first commit, save your editor files and record the actual changes in README and CHANGELOG, then run:

```bash
git status
git diff
git add .
git diff --cached --stat
git diff --cached
```

After reviewing the staged contents, create the first version:

```bash
git commit -m "Initialize ECE284 final project"
git log --oneline -5
git status
```

Success at this step means the version is saved locally, not yet uploaded. `git diff` does not show the contents of untracked new files; after `git add`, inspect new files with `git diff --cached`.

## 6. Preserve the Existing Remote Commit and Upload

`origin` is already configured as `https://github.com/CreamPumpkinCat/ece284-final-project.git`. Inspect it with:

```bash
git remote -v
```

The following connection command is retained for a future checkout that lacks `origin`. Skip it in the current repository, where `origin` already exists:

```bash
git remote add origin "https://github.com/CreamPumpkinCat/ece284-final-project.git"
git remote -v
```

The local project and the remote initialization began independently. The remote initialization `4da8ae5` contained `.gitattributes` (66 bytes). Merge `009dd7a` preserved both histories, and the first push completed successfully. The following commands document that one-time bootstrap procedure and should not be repeated as a daily workflow:

```bash
git fetch origin
git log --oneline origin/main -5
git merge origin/main --allow-unrelated-histories -m "Preserve GitHub repository initialization"
git log --oneline --graph -5
git status
```

`fetch` downloads remote history without replacing local files. The merge joins the two histories and brings the remote `.gitattributes` into the project. Complete the merge and resolve any reported conflict before uploading. Then run:

```bash
git push -u origin main
```

`origin` is a local name for the remote URL; adding the URL does not upload anything. The first `push -u` uploads the merged `main` history and sets its upstream relationship, so subsequent uploads can use `git push`. After uploading, refresh the repository page and check the project files, preserved `.gitattributes`, commit history, and **Private** label. See [GitHub's local repository import workflow](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github) for the general connection and upload commands.

If author information is missing, check step 3. If authentication fails, check step 4 and the remote account. If the merge or push reports a conflict or another unexpected change, keep the error output for diagnosis. Do not force push or discard the existing remote commit.

## 7. Daily Workflow After Completing a Task

Save your code and documentation, update the README's structure, status, and usage examples, and record the actual time, changes, and verification results in CHANGELOG. Then run:

```bash
git status
git diff
git add .
git diff --cached --stat
git diff --cached
git commit -m "Describe the completed change"
git push
git log --oneline -5
git status
```

Replace the commit message with a concrete description of the completed work, such as `Add integer convolution reference`. Aim for one clearly described task per commit. Only committed versions become part of Git history, and only successfully pushed commits appear on GitHub.

## 8. What This Project Uploads

Version control includes source code, configuration, README, CHANGELOG, environment documentation and snapshots, the directory skeleton, existing reference PDFs, Notebooks, ZIP archives, and small verification vectors. The root `.gitignore` excludes downloaded datasets, large training and simulation/FPGA outputs, system caches, and local credentials. Ignoring a file does not delete it locally.

`.gitkeep` preserves empty directories. Git does not store empty directories by themselves, so these placeholder files must be committed. To check whether a file is ignored, run `git check-ignore -v FILE_PATH`, replacing `FILE_PATH` with the actual path. Check the actual file list after initial staging. Ignore rules do not automatically remove files that are already tracked. See [GitHub: ignoring files](https://docs.github.com/en/get-started/git-basics/ignoring-files).

## 9. Clone on a Server

Install Git and [GitHub CLI](https://cli.github.com/) on the server if they are unavailable. The repository is private, so authenticate there with the account that has access. Browser sign-in and credential settings on the Mac are local to that machine and do not transfer with a clone. Do not copy the Mac-specific `/opt/homebrew/bin/gh` helper configuration.

```bash
gh auth login --hostname github.com --git-protocol https --web
gh auth setup-git --hostname github.com
git clone https://github.com/CreamPumpkinCat/ece284-final-project.git
cd ece284-final-project
git status
git log -1 --oneline
```

Follow the device code and URL printed by `gh auth login`. On a server without a browser, open that URL in the browser on your own computer and enter the server's current code. GitHub account passwords are not accepted for HTTPS Git authentication; the CLI handles credentials after login. See the official [login instructions](https://cli.github.com/manual/gh_auth_login), [Git credential setup](https://cli.github.com/manual/gh_auth_setup-git), and [cloning guide](https://docs.github.com/en/repositories/creating-and-managing-repositories/cloning-a-repository).

This clone contains all versioned project files and history, including the reference snapshots. It does not need `--recurse-submodules`. Ignored datasets, checkpoints, large training/build results, and temporary validation artifacts are not present. Use `environment.yml` and the [Linux/CUDA setup guide](../../ENVIRONMENT_SETUP.md#linuxcuda-server-setup), download CIFAR-10, and follow the [README handoff](../../README.md#handoff-to-a-server-agent) before running the full experiment.

If the server already has this clone, save and inspect its local changes, then update the existing checkout rather than cloning into it again:

```bash
cd ece284-final-project
git status
git pull --ff-only origin main
```

If a fast-forward update is refused because both machines have new commits, inspect the histories before merging; do not force push or reset away either machine's work. Before creating new commits on the server, set the author in that clone if needed:

```bash
git config --local user.name "CreamPumpkinCat"
git config --local user.email "163966003+CreamPumpkinCat@users.noreply.github.com"
```

Commit and push server code/documentation changes using step 7. Pull them on the Mac before making further changes there. Store large experiment outputs separately; committing progress notes does not upload ignored checkpoints.
