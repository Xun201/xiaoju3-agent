# -*- coding: utf-8 -*-
"""relay_deploy.py — 云中继一键部署（批204：用户自己买的 Ubuntu/Debian 服务器）。

目标：用户在小橘控制台点一下「部署中继」，几分钟装好——不许敲命令、传
文件、配 systemd。流程编排在本模块，SSH 执行器可注入（单测用假执行器，
绝不真连外部服务器）。

步骤（与控制台人话文案一一对应）：
  0 正在连接      SSH 连上 + 系统识别（只支持 Ubuntu/Debian 系）
  1 检查环境      python3 / openssl 在位
  2 安装依赖      apt update + python3-aiohttp（系统包=最稳，不走 pip 镜像）
  3 上传程序      server.py/auth.py 落 /opt/xiaoju3-relay/（旧文件先备份=幂等升级）
  4 生成证书      openssl 自签（SAN 含用户填的地址/IP + localhost/127.0.0.1）
  5 配置开机自启  systemd unit + enable --now
  6 放行端口      ufw 已启用才 allow；没启用=提示云厂商安全组（非致命）
  7 健康检查      curl -k https://127.0.0.1:<port>/health 期望 ok:true（重试 5 次）
  8 完成

安全纪律：用户密码只用于 SSH 连接（参数内存传递），绝不进命令行、日志、
步骤详情、返回体；失败自动回滚（停用刚配置的服务），半截不留。
两份程序文件随发行包带上（spec datas：_dev/relay 直进 _MEIPASS，机箱原则；
开发态直读仓库 _dev/relay，无副本漂移）。
"""
import ipaddress
import os
import sys
import time

STEP_NAMES = ["正在连接", "检查环境", "安装依赖", "上传程序", "生成证书",
              "配置开机自启", "放行端口", "健康检查", "完成"]

RELAY_DIR = "/opt/xiaoju3-relay"


class DeployError(Exception):
    """带步骤号的部署失败（message=人话步骤+原文错误尾巴）。"""

    def __init__(self, step_index, message):
        super().__init__(message)
        self.step_index = step_index
        self.step_name = STEP_NAMES[step_index] if 0 <= step_index < len(STEP_NAMES) else "?"


def relay_cloud_file(name):
    """随包解析两份中继程序文件：frozen=_MEIPASS/_dev/relay > 开发仓 _dev/relay。"""
    cands = []
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        cands.append(os.path.join(meipass, "_dev", "relay", name))
    cands.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "_dev", "relay", name))
    for c in cands:
        if os.path.exists(c):
            return c
    return cands[-1]


def build_service_unit(port, run_user):
    """systemd unit（骨架=_dev/relay/cloud/xiaoju-relay.service，改用户/路径/
    解释器——依赖用 apt 系统 python3-aiohttp，不建 venv）。"""
    return "\n".join([
        "[Unit]",
        "Description=xiaoju3 relay signaling server (RS1/RS2)",
        "After=network-online.target",
        "Wants=network-online.target",
        "",
        "[Service]",
        "Type=simple",
        "User=%s" % run_user,
        "WorkingDirectory=%s" % RELAY_DIR,
        "ExecStart=/usr/bin/python3 %s/server.py --host 0.0.0.0 --port %d" % (
            RELAY_DIR, port),
        "Restart=always",
        "RestartSec=5",
        "NoNewPrivileges=true",
        "ProtectSystem=full",
        "ProtectHome=true",
        "LimitNOFILE=8192",
        "",
        "[Install]",
        "WantedBy=multi-user.target",
        "",
    ])


def _san_items(host):
    """证书 SAN：localhost/127.0.0.1 恒在；用户地址按 IP/域名各归各位。"""
    items = ["DNS:localhost", "IP:127.0.0.1"]
    try:
        ipaddress.ip_address(host)
        items.append("IP:%s" % host)
    except ValueError:
        items.append("DNS:%s" % host)
    return items


class ParamikoExecutor(object):
    """真 SSH 执行器（生产用）。run=exec_command；put_file=SFTP。"""

    def __init__(self, host, ssh_port, username, password=None, key_path=None):
        self.host = host
        self.ssh_port = ssh_port
        self.username = username
        self.password = password          # 只在本对象内存里，绝不落任何文本
        self.key_path = key_path
        self.client = None

    def connect(self):
        import paramiko
        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        kwargs = {"hostname": self.host, "port": self.ssh_port,
                  "username": self.username,
                  "allow_agent": False, "look_for_keys": False, "timeout": 15}
        if self.key_path:
            kwargs["key_filename"] = self.key_path
        if self.password:
            kwargs["password"] = self.password
        self.client.connect(**kwargs)

    def run(self, cmd, timeout=180, input_text=None):
        _, out, err = self.client.exec_command(cmd, timeout=timeout)
        if input_text is not None:
            chan = out.channel
            chan.sendall(input_text.encode("utf-8"))
            chan.shutdown_write()
        code = out.channel.recv_exit_status()
        return code, out.read().decode("utf-8", "replace"), \
            err.read().decode("utf-8", "replace")

    def put_file(self, local_path, remote_path):
        sftp = self.client.open_sftp()
        try:
            sftp.put(local_path, remote_path)
        finally:
            sftp.close()

    def close(self):
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
            self.client = None


class FakeExecutor(object):
    """测试桩：脚本化应答（tests 注入，绝不真连）。"""

    def __init__(self, script=None):
        # script: list[(substring 判据, (code, out, err))]
        self.script = script or []
        self.commands = []
        self.files = {}
        self.connect_called = False
        self.closed = False

    def connect(self):
        self.connect_called = True

    def run(self, cmd, timeout=180, input_text=None):
        self.commands.append(cmd)
        if input_text is not None:
            self.files["__stdin_last__"] = input_text
        for probe, resp in self.script:
            if probe in cmd:
                return resp
        return 0, "", ""

    def put_file(self, local_path, remote_path):
        with open(local_path, "rb") as fh:
            self.files[remote_path] = fh.read()

    def close(self):
        self.closed = True


def deploy_relay(host, username, server_port=8443, ssh_port=22,
                 password=None, key_path=None, executor=None,
                 on_step=None, log=None):
    """跑完整部署。on_step(index, state, detail) 汇报进度；log(行) 记人话。
    返回 {ok:True, address:'wss://host:port', online_files:[...]}。
    失败抛 DeployError（已自动回滚刚配置的服务）。"""
    ex = executor or ParamikoExecutor(host, ssh_port, username,
                                      password=password, key_path=key_path)
    state = {"service_configured": False}

    def step(i, state_, detail=""):
        if on_step:
            try:
                on_step(i, state_, detail)
            except Exception:
                pass

    def run_checked(i, cmd, what, timeout=300, input_text=None):
        code, out, err = ex.run(cmd, timeout=timeout, input_text=input_text)
        if code != 0:
            tail = (err or out or "").strip().splitlines()[-4:]
            raise DeployError(i, "%s失败：%s" % (what, " | ".join(tail) or
                                               ("exit %d" % code)))
        return out

    try:
        # 0 正在连接 + 系统识别
        step(0, "run", "连接 %s:%d…" % (host, ssh_port))
        try:
            ex.connect()
        except Exception as e:
            raise DeployError(0, "连不上服务器（%s:%d）：%s" % (host, ssh_port, e))
        step(0, "done", "已连上")
        code, out, _ = ex.run(". /etc/os-release 2>/dev/null; echo $ID")
        distro = (out or "").strip().lower()
        if ("ubuntu" not in distro) and ("debian" not in distro):
            raise DeployError(0, "暂不支持这个系统（检测到 %s）——请用 "
                                 "Ubuntu 22.04/24.04" % (distro or "未知"))
        # 1 检查环境
        step(1, "run", "检查 python3 / openssl…")
        run_checked(1, "python3 --version", "python3 检查")
        run_checked(1, "openssl version", "openssl 检查")
        step(1, "done", "python3 / openssl 都在")
        # 2 安装依赖（apt 系统包；无 venv=最稳）
        step(2, "run", "安装 python3-aiohttp（第一次可能要一两分钟）…")
        run_checked(2, "sudo -n apt-get update -y", "apt update", timeout=600)
        run_checked(2, "sudo -n env DEBIAN_FRONTEND=noninteractive "
                       "apt-get install -y python3-aiohttp",
                    "安装 python3-aiohttp", timeout=600)
        run_checked(2, "python3 -c 'import aiohttp'", "aiohttp 导入自检")
        step(2, "done", "依赖装好了")
        # 3 上传程序（旧文件逐个备份=幂等升级；目录归属当前用户让 SFTP 可写）
        step(3, "run", "上传连接站程序…")
        run_checked(3, "sudo -n mkdir -p %s && sudo -n chown -R %s %s"
                    % (RELAY_DIR, username, RELAY_DIR), "创建程序目录")
        ts = int(time.time())
        for name in ("server.py", "auth.py"):
            run_checked(3, "if [ -f %s/%s ]; then cp -a %s/%s %s/%s.bak-%d; "
                           "fi" % (RELAY_DIR, name, RELAY_DIR, name,
                                   RELAY_DIR, name, ts),
                        "备份旧 %s" % name)
        local = relay_cloud_file("server.py")
        try:
            ex.put_file(local, RELAY_DIR + "/server.py")
            ex.put_file(relay_cloud_file("auth.py"), RELAY_DIR + "/auth.py")
        except Exception as e:
            raise DeployError(3, "上传失败：%s" % e)
        step(3, "done", "程序已上传（旧文件已备份为 .bak-%d）" % ts)
        # 4 生成证书
        step(4, "run", "生成自签证书…")
        san = ",".join(_san_items(host))
        run_checked(4, "openssl req -x509 -newkey rsa:2048 -nodes -days 3650 "
                       "-subj '/CN=xiaoju3-relay' -addext "
                       "'subjectAltName=%s' -keyout %s/relay_key.pem "
                       "-out %s/relay_cert.pem" % (san, RELAY_DIR, RELAY_DIR),
                    "生成证书")
        step(4, "done", "证书就绪")
        # 5 配置开机自启
        step(5, "run", "配置开机自启…")
        unit = build_service_unit(server_port, username)
        run_checked(5, "sudo -n tee /etc/systemd/system/xiaoju-relay.service "
                       "> /dev/null", "写入服务配置",
                    input_text=unit)
        run_checked(5, "sudo -n systemctl daemon-reload", "daemon-reload")
        run_checked(5, "sudo -n systemctl enable --now xiaoju-relay",
                    "启动并设自启")
        state["service_configured"] = True
        step(5, "done", "服务已启动，重启服务器也会自己起来")
        # 6 放行端口
        step(6, "run", "放行端口 %d/tcp…" % server_port)
        code, out, _ = ex.run("sudo -n ufw status")
        if "Status: active" in (out or ""):
            run_checked(6, "sudo -n ufw allow %d/tcp" % server_port,
                        "ufw 放行")
            step(6, "done", "ufw 已放行 %d/tcp" % server_port)
        else:
            step(6, "done", "服务器没开 ufw——请到云厂商控制台的"
                            "「安全组/防火墙」里放行 %d/tcp，否则外面连不进来"
                            % server_port)
        # 7 健康检查
        step(7, "run", "健康检查…")
        health_ok = False
        last_out = ""
        for attempt in range(5):
            code, out, _ = ex.run("curl -sk https://127.0.0.1:%d/health"
                                  % server_port, timeout=30)
            last_out = (out or "").strip()
            if code == 0 and '"ok"' in last_out and "true" in last_out:
                health_ok = True
                break
            time.sleep(2)
        if not health_ok:
            raise DeployError(7, "健康检查没通过（服务可能没起来）。原文：%s"
                                 % (last_out[:200] or "无输出"))
        step(7, "done", "连接站响应正常")
        step(8, "done", "wss://%s:%d" % (host, server_port))
        if log:
            log("部署完成：%s" % ("wss://%s:%d" % (host, server_port)))
        return {"ok": True, "address": "wss://%s:%d" % (host, server_port)}
    except DeployError:
        # 回滚：服务已配置但后续失败 → 停用，半截不留
        if state["service_configured"]:
            try:
                ex.run("sudo -n systemctl stop xiaoju-relay || true")
                ex.run("sudo -n systemctl disable xiaoju-relay || true")
                if log:
                    log("已回滚：刚配置的服务已停用")
            except Exception:
                pass
        raise
    finally:
        ex.close()
