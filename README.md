# 把 Redis 持久化测试从 800 行 Shell 换成 30 行 pytest，排错效率翻了 10 倍

> 本文配套源码。完整文章见 [DevOS Blog](https://github.com/baofugege)

凌晨两点，我被报警电话炸醒——用户积分数据全部回滚到了 3 小时前。查了半天，发现是运维改了 `redis.conf` 里的 `save` 参数，RDB 快照从 5 分钟变成了 3 小时一次，节点重启后大量热数据直接蒸发。更憋屈的是，这个配置变更是“手工测试”通过的——那位同事把 Redis 重启了一下，看见 key 还在，就认为持久化没问题。我对着屏幕骂了一句：“这种测试，测了跟没测有什么区别？”

第二天，我把整个持久化验证体系直接推倒重来，用 **pytest + Docker** 搭了一套自动化测试方案，**原来写 800 行 Shell 还要搞 2 小时的环境，现在 30 行 pytest 几分钟跑完**，最关键的是：任何持久化配置上的骚操作，都能在 10 秒内给出“丢没丢数据”的铁证。

## 问题拆解：为什么用 Shell/Docker 手动测持久化等于没测？

## 快速开始

```bash
git clone https://github.com/baofugege/把-redis-持久化测试从-800-行-shell-换成-30-行-pytes.git
pip install -r requirements.txt  # 如果有依赖
python main.py
```

## 代码结构

- **下面的代码解决一个问题：**验证 RDB 持久化在 Redis 进程被 `kill -9` 杀掉后，最近一次 BGSAVE 之后的数据是否全部丢失（按预期丢失，**
- ****这段代码解决了什么？** 过去手工测试最怕“上次跑的容器没停干净”或者“数据文件残留污染下次测试”，这个 fixture 用 `tmp_path` 给每个测**
- **这个测试用例用最暴力的 `SIGKILL`，验证了 **RDB 的“一致性恢复边界”**：上一条 BGSAVE 之前的数据一个不丢，之后的全部消失，不多不少。过**
- **如果你不想从零搭建，我把这套测试模板抽成了一个 repo：`redis-persist-pytest`，里面包含所有 fixture 和参数化用例。本地只需：**

## License

MIT
