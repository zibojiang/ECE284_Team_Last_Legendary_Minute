# 原始来源归档

[Team_Repo](Team_Repo/README.md) 保存团队各分支的固定源码快照、来源 manifest、原始报告和本机复跑记录。它已从仓库顶层迁入这里；当前 Part1–4 运行入口使用整合后的源码，不读取本归档。

快照内文件及历史结果保持原字节，历史命令和路径按生成时状态解读。归档不是编译缓存，也不是当前工程的开发入口。

从仓库根目录校验快照：

```powershell
python -B archive/Team_Repo/sync_team_repo.py --verify
```

当前目录与复现入口见 [项目目录说明](../README_STRUCTURE.md)；本次迁移检查见 [扩展整合记录](../docs/integration/EXTENSIONS_REORGANIZATION.md)。
