# S600 无线 SSH 接入与测试 SOP（供开发者及 Codex 读取）

```yaml
sop_version: 1
updated: 2026-12-06
device: D-Robotics RDK S600 MCB V1p0
hostname: DROBOT.local
current_ipv4: 10.20.45.42
ssh_port: 22
shared_ssh_user: s600dev
wifi_ssid: DDC2026-hackathon-Y
host_ed25519_fingerprint: SHA256:g/P+9XgHaEtI/sOcsc1IHfLSPgJvSVsKCaeJ2FufooM
project_path: /home/s600dev/s600-control-link
control_scope: simulated actuator only
```

## 0. Codex 执行约束

- 不读取、复制或上传任何私钥、root 密码或他人的 `.session` 文件。Wi-Fi 密码只通过管理员指定的安全渠道获取，不写入文档、代码或日志。
- 不尝试默认或他人账号密码、不扫描网段、不进行密码爆破、不关闭 SSH 服务或防火墙。
- 不覆盖已有 `~/.ssh/config`；只能保留原内容并追加本 SOP 的配置。
- 不连接或驱动真实飞控、舵机、电机。本 SOP 只适用于模拟执行器。
- 不将 Wi-Fi/SSH 延迟当作 S600 本机控制延迟，不宣称无线链路满足 200 µs。
- 未经管理员或当前协调人明确同意，不申请控制租约、不执行 `arm`、不重启 S600 服务。
- `<NAME>` 替换为管理员登记的英文代号，例如 `alice`。不要替换为 root 或共用名称。

## 1. 接入流程

```text
开发者生成并提交 SSH 公钥
        ↓
管理员校验公钥并添加到 S600 的 s600dev 账号
        ↓
开发者连接指定 Wi-Fi
        ↓
校验 S600 主机指纹，通过 SSH 公钥免密登录
        ↓
运行 status → shadow → 协调后的 control 测试
        ↓
release、退出；管理员可单独吊销该开发者公钥
```

## 2. 开发者需要提供的信息

只提供以下信息：

```text
英文代号 <NAME>：
团队/联系方式：
SSH 公钥（完整单行，以 ssh-ed25519 等开头）：
公钥指纹（可选）：
计划用途：status / shadow / control 中的一项或多项：
预计测试时间：
```

如果没有 SSH 密钥，在自己的电脑上生成一对**专用密钥**：

```bash
ssh-keygen -t ed25519 -f ~/.ssh/s600_dev_ed25519 -N '' -C "<NAME>-s600"
chmod 600 ~/.ssh/s600_dev_ed25519
ssh-keygen -lf ~/.ssh/s600_dev_ed25519.pub
```

提交 `~/.ssh/s600_dev_ed25519.pub` 的内容。**绝对不要提交没有 `.pub` 后缀的私钥文件。**

## 3. 管理员需要完成的工作

### 3.1 首次一次性准备共享账号

本节只由管理员在 S600 的 root 管理会话中执行，普通开发者和其 Codex 不得执行。

当前 root 测试服务使用相同 UDP 端口。先确认其为模拟服务并停止：

```bash
cd /root/s600-control-link
./build/s600_client status
kill "$(cat generated/server.pid)"
```

创建共享非 root 账号并部署一份独立项目：

```bash
id s600dev >/dev/null 2>&1 || useradd --create-home --shell /bin/bash s600dev
install -d -m 700 -o s600dev -g s600dev /home/s600dev/.ssh
if [ ! -e /home/s600dev/.ssh/authorized_keys ]; then
  install -m 600 -o s600dev -g s600dev /dev/null /home/s600dev/.ssh/authorized_keys
fi
install -d -o s600dev -g s600dev /home/s600dev/s600-control-link

tar -C /root/s600-control-link \
  --exclude=build --exclude=build-sanitized --exclude=generated --exclude=.deps \
  -cf - . | tar -C /home/s600dev/s600-control-link -xf -
chown -R s600dev:s600dev /home/s600dev/s600-control-link

runuser -u s600dev -- bash -lc \
  'cd /home/s600dev/s600-control-link && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j4'
```

创建 `/etc/systemd/system/s600-control.service`：

```ini
[Unit]
Description=S600 simulated local control service
After=network.target

[Service]
Type=simple
User=s600dev
Group=s600dev
WorkingDirectory=/home/s600dev/s600-control-link
ExecStart=/home/s600dev/s600-control-link/build/s600_server --udp-port 9444 --deadman-ms 500
Restart=on-failure
RestartSec=1

[Install]
WantedBy=multi-user.target
```

启动并检查：

```bash
systemctl daemon-reload
systemctl enable --now s600-control
systemctl status s600-control --no-pager
runuser -u s600dev -- /home/s600dev/s600-control-link/build/s600_client status
```

预期返回 `"status":"ok"`。该服务仍是模拟执行器，不代表已连接飞控。

### 3.2 为每位开发者添加公钥

将开发者提交的公钥保存为 `/root/onboarding/<NAME>.pub`，然后执行：

```bash
ssh-keygen -lf /root/onboarding/<NAME>.pub
cat /root/onboarding/<NAME>.pub >> /home/s600dev/.ssh/authorized_keys
chown s600dev:s600dev /home/s600dev/.ssh/authorized_keys
chmod 600 /home/s600dev/.ssh/authorized_keys
```

记录公钥指纹、开发者和授权日期。不要复制其私钥，不需要为其创建 Linux 密码。

### 3.3 管理员返回给开发者的信息

```text
SSH 主机：DROBOT.local；无法解析时使用 10.20.45.42
SSH 用户：s600dev
SSH 端口：22
主机 ED25519 指纹：SHA256:g/P+9XgHaEtI/sOcsc1IHfLSPgJvSVsKCaeJ2FufooM
Wi-Fi：DDC2026-hackathon-Y
Wi-Fi 密码：通过独立安全渠道发送，不写入本文档或代码
项目目录：/home/s600dev/s600-control-link
开发者代号：<NAME>
```

当前 IP 由 DHCP 分配，可能变化。管理员应在开发者连接前重新确认：

```bash
ip -brief address show dev wlan0
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

## 4. 开发者连接哪个网络

1. 连接 `DDC2026-hackathon-Y`。密码从管理员指定的安全渠道获得。
2. 不需要与 S600 使用相同设备或相同 Wi-Fi 频段，但必须在同一可路由局域网内。
3. 如果 ping 和 SSH 均失败，检查是否连接了错误 SSID、Wi-Fi 是否开启客户端隔离、IP 是否变化。
4. 不进行全网段扫描。只检查管理员给出的主机和 22 端口。

```bash
ping -c 4 DROBOT.local
# mDNS 不可用时：
ping -c 4 10.20.45.42
```

## 5. 首次 SSH 配置与指纹校验

在自己的电脑上保留原 SSH 配置并追加：

```sshconfig
Host s600-team
    HostName DROBOT.local
    User s600dev
    Port 22
    IdentityFile ~/.ssh/s600_dev_ed25519
    IdentitiesOnly yes
    PreferredAuthentications publickey
    StrictHostKeyChecking accept-new
    ConnectTimeout 5
    ServerAliveInterval 15
    ServerAliveCountMax 3
    ControlMaster auto
    ControlPath ~/.ssh/s600-cm-%C
    ControlPersist 10m
```

如果 `DROBOT.local` 无法解析，将 `HostName` 改为管理员提供的当前 IP。

首次连接：

```bash
ssh s600-team
```

首次显示的 ED25519 指纹必须与下面完全一致：

```text
SHA256:g/P+9XgHaEtI/sOcsc1IHfLSPgJvSVsKCaeJ2FufooM
```

不一致则立即断开并联系管理员，不输入密码、不继续执行命令。匹配后接受主机密钥；之后不应再要求账号密码。

验证：

```bash
ssh s600-team 'hostname; id; cd /home/s600dev/s600-control-link && ./build/s600_client status'
```

预期主机名为 `drobot`，用户为 `s600dev`，客户端返回 `"status":"ok"`。

## 6. 开发者测试步骤

共享账号下，每个人必须使用自己独立的状态文件，防止覆盖他人会话：

```bash
NAME=<NAME>
STATE=/tmp/s600-$NAME.session
cd /home/s600dev/s600-control-link
```

### 6.1 只读检查（任何已授权开发者）

```bash
./build/s600_client status
```

### 6.2 影子测试（不需要控制时段）

```bash
./build/s600_client --state "$STATE" request-shadow --lease-ms 10000
./build/s600_client --state "$STATE" send --channels 1,2,3,4 --wait-echo
./build/s600_client status
./build/s600_client --state "$STATE" release
```

影子命令可以获得 echo，但物理状态中的 `last_sequence` 不应由影子命令增加。只在系统空闲时比较影子测试前后的值；如果其他控制者正在测试，不要据此判断失败。

### 6.3 控制测试（必须先获得管理员/当前协调人同意）

```bash
./build/s600_client --state "$STATE" request-control --lease-ms 10000
./build/s600_client --state "$STATE" arm
./build/s600_client --state "$STATE" send --channels 1,2,3,4 --wait-echo
./build/s600_client status
./build/s600_client --state "$STATE" release
```

如果 `request-control` 返回 `busy`，说明已有控制者。不得强制抢占，等待协调。测试结束必须执行 `release`，并确认 `active_session_id` 为 `0`。

## 7. 共享账号规则

- `s600dev` 是互信开发模式，不提供人员之间的强隔离。
- 不读取、删除、续租或释放他人的 `.session` 文件。
- 同一时间只有一个控制租约；多个 status/shadow 客户端可以并存。
- 任何本地开发者都可能执行撤销或模拟急停。急停用于安全，不用于争夺控制权。
- 如果多人需要权限隔离、个人审计或租户配额，管理员必须改用独立 Linux 账号；不要使用本共享账号 SOP 冒充完整多租户方案。

## 8. 延迟解释

- Wi-Fi ping 和 SSH 请求通常是毫秒级，可能出现几十到几百毫秒抖动。
- `s600_bench` 在 S600 本机测量 Unix Socket/UDP loopback RTT，不能证明 Wi-Fi 或 THOR→S600 单向延迟。
- 本 SOP 不进行 200 µs 无线实时性验收，也不进行物理飞行验收。

## 9. 退出与吊销

开发者完成测试：

```bash
./build/s600_client --state "$STATE" release
exit
# 如需关闭本机复用的 SSH 主连接：
ssh -O exit s600-team
```

开发者私钥遗失、人员离开或授权到期时，管理员：

1. 从 `/home/s600dev/.ssh/authorized_keys` 中只删除该开发者的公钥行。
2. 检查并释放其活动会话，不清空其他人的授权。
3. 保存必要的审计记录，不删除整个共享账号或服务。

## 10. 完成判定

一次接入只有同时满足以下条件才算完成：

- 指定 Wi-Fi 下能访问管理员提供的 S600 地址。
- 主机指纹匹配，公钥登录成功且无需账号密码。
- `s600_client status` 返回 `ok`。
- 影子测试不改变物理输出状态。
- 控制测试无并发抢占，结束后 `active_session_id=0`。
- 没有连接真实执行器，没有泄露密码、私钥或他人会话文件。
