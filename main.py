"""
Auto-generated companion code from DevOS blog post.
Run: python main.py
"""

# 下面的代码解决一个问题：**验证 RDB 持久化在 Redis 进程被 `kill -9` 杀掉后，最近一次 BGSAVE 之后的数据是否全部丢失（按预期丢失，但不能多丢）**。
# conftest.py
import pytest
import docker
import redis
import time
import os

REDIS_IMAGE = "redis:7.2"  # 固定版本，避免 CI 上拉取 latest 导致不一致

@pytest.fixture(scope="function")
def rdb_container(tmp_path):
    """
    启动一个配置了 RDB 持久化的 Redis 容器，数据文件写入临时目录。
    tmp_path 是 pytest 提供的临时路径，每个测试函数独立，互不干扰。
    """
    client = docker.from_env()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    
    container = client.containers.run(
        image=REDIS_IMAGE,
        name=f"redis-rdb-test-{os.getpid()}",  # 避免容器重名
        command=[
            "redis-server",
            "--save 900 1",        # 900秒内至少1次修改则保存，这里故意设大，手动控制BGSAVE
            "--save 300 10",
            "--save 60 10000",
            "--dir /data",
            "--dbfilename dump.rdb"
        ],
        volumes={str(data_dir): {"bind": "/data", "mode": "rw"}},
        ports={"6379/tcp": None},  # 让 Docker 分配随机端口
        detach=True,
        remove=True          # 容器停止后自动删除，不留垃圾
    )
    # 等待 Redis 就绪
    port = int(container.attrs["NetworkSettings"]["Ports"]["6379/tcp"][0]["HostPort"])
    r = redis.Redis(host="localhost", port=port, decode_responses=True)
    for _ in range(30):
        try:
            if r.ping():
                break
        except redis.ConnectionError:
            time.sleep(0.1)
    else:
        raise RuntimeError("Redis 容器启动超时")

    yield {"container": container, "client": r, "data_dir": str(data_dir)}

    # teardown：确保容器被干掉（即使已经 remove=True 但以防万一）
    try:
        container.kill()
    except docker.errors.APIError:
        pass


# ---
# **这段代码解决了什么？** 过去手工测试最怕“上次跑的容器没停干净”或者“数据文件残留污染下次测试”，这个 fixture 用 `tmp_path` 给每个测试单独的文件目录，容器用完就自动删除，环
# test_rdb_crash_consistency.py
import time
import os
import signal

def test_rdb_persistence_after_bgsave_and_kill9(rdb_container):
    """
    场景：做一次 BGSAVE，写入新数据，然后 kill -9 杀掉 Redis。
    预期：重启后只有 BGSAVE 之前的数据，BGSAVE 之后写入的全丢。
    """
    r = rdb_container["client"]
    container = rdb_container["container"]
    
    # 阶段1：写入一批永久数据并保存
    r.set("perm:user:1", "alice")
    r.set("perm:score", 100)
    r.bgsave()
    # 等待 BGSAVE 完成
    while r.info("persistence").get("rdb_bgsave_in_progress") == 1:
        time.sleep(0.1)
    
    # 阶段2：再写入一批“易失”数据，不执行保存
    r.set("temp:session", "abc123")
    r.set("temp:cart", 42)
    
    # 阶段3：模拟宕机——直接 SIGKILL
    container.kill(signal="SIGKILL")
    # 等待容器退出
    try:
        container.wait(timeout=10)
    except:
        pass
    
    # 阶段4：用相同数据目录重新启动容器
    docker_client = __import__("docker").from_env()
    data_dir = rdb_container["data_dir"]
    container2 = docker_client.containers.run(
        image="redis:7.2",
        command=["redis-server", "--dir /data", "--dbfilename dump.rdb"],
        volumes={data_dir: {"bind": "/data", "mode": "rw"}},
        ports={"6379/tcp": None},
        detach=True,
        remove=True
    )
    port2 = int(container2.attrs["NetworkSettings"]["Ports"]["6379/tcp"][0]["HostPort"])
    r2 = __import__("redis").Redis(host="localhost", port=port2, decode_responses=True)
    time.sleep(0.5)
    
    # 断言：持久化数据必须还在
    assert r2.get("perm:user:1") == "alice", "持久 key 丢失，RDB 恢复失败"
    assert r2.get("perm:score") == "100", "数字 key 应恢复为字符串，Redis 里数值自动编码"
    # 断言：未持久化数据应该全部丢失
    assert r2.get("temp:session") is None, "未执行 BGSAVE 的数据不应该恢复"
    assert r2.get("temp:cart") is None, "掉电后未刷入 RDB 的数据必须丢失，否则不符合预期"
    
    container2.kill()


# ---
# 这个测试用例用最暴力的 `SIGKILL`，验证了 **RDB 的“一致性恢复边界”**：上一条 BGSAVE 之前的数据一个不丢，之后的全部消失，不多不少。过去靠手工 `docker restart
import pytest
from redis import Redis
# 这段代码解决“各种持久化配置下数据恢复行为”的批量验证，
# 用 pytest.mark.parametrize 驱动不同启动命令，一个测试函数覆盖所有模式。

@pytest.mark.parametrize("redis_command", [
    pytest.param(["redis-server", "--save 60 1", "--dir /data"], id="rdb"),
    pytest.param(["redis-server", "--appendonly yes", "--appendfsync everysec", "--dir /data"], id="aof"),
    pytest.param(["redis-server", "--appendonly yes", "--aof-use-rdb-preamble yes", "--dir /data"], id="mixed"),
])
def test_data_survives_graceful_shutdown(tmp_path, redis_command):
    client = __import__("docker").from_env()
    data = tmp_path / "data"
    data.mkdir()
    import os
    container = client.containers.run(
        image="redis:7.2",
        command=redis_command,
        volumes={str(data): {"bind": "/data", "mode": "rw"}},
        ports={"6379/tcp": None},
        detach=True, remove=True
    )
    port = int(container.attrs["NetworkSettings"]["Ports"]["6379/tcp"][0]["HostPort"])
    r = Redis(host="localhost", port=port, decode_responses=True)
    # 等待启动
    import time
    for _ in range(20):
        try:
            r.ping()
            break
        except:
            time.sleep(0.1)
    r.set("key", "graceful-shutdown-test")
    # 优雅停止容器（发送SIGTERM）
    container.stop(timeout=10)
    # 重新从同一数据目录启动
    container2 = client.containers.run(
        image="redis:7.2",
        command=redis_command,
        volumes={str(data): {"bind": "/data", "mode": "rw"}},
        ports={"6379/tcp": None},
        detach=True, remove=True
    )
    port2 = int(container2.attrs["NetworkSettings"]["Ports"]["6379/tcp"][0]["HostPort"])
    r2 = Redis(host="localhost", port=port2, decode_responses=True)
    time.sleep(0.5)
    assert r2.get("key") == "graceful-shutdown-test", f"{redis_command} 模式下数据丢失"
    container2.kill()


# ---
# 如果你不想从零搭建，我把这套测试模板抽成了一个 repo：`redis-persist-pytest`，里面包含所有 fixture 和参数化用例。本地只需：
git clone https://github.com/baofugege/redis-persist-pytest
cd redis-persist-pytest
pip install redis docker pytest
pytest -v
