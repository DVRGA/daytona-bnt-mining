#!/bin/bash
# Run once inside a Daytona sandbox AFTER super.sh is deployed to /opt/seine/.
# Daytona base image has NO systemd; PID1 = "/usr/local/bin/daytona python3".
# Wrapping python3 gives us a real boot hook (the VM re-runs "python3" on start).
# Idempotent: safe to run again.
set -e
if [ ! -f /usr/local/bin/python3.real ]; then
  mv /usr/local/bin/python3 /usr/local/bin/python3.real
  cat > /usr/local/bin/python3 <<'WRAP'
#!/bin/bash
if [ -f /etc/seine-autostart ] && ! pgrep -f 'supervisord.*seine-supervisor' >/dev/null 2>&1 && [ -x /opt/seine/super.sh ]; then
  nohup /bin/bash /opt/seine/super.sh >/var/log/seine-autostart.log 2>&1 &
fi
exec /usr/local/bin/python3.real "$@"
WRAP
  chmod +x /usr/local/bin/python3
fi
touch /etc/seine-autostart
mkdir -p /etc/systemd/system/multi-user.target.wants
cat > /etc/systemd/system/seine-miner.service <<'UNIT'
[Unit]
Description=BNT Seine miner (supervisord)
After=network-online.target
[Service]
Type=forking
ExecStart=/bin/bash /opt/seine/super.sh
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
ln -sf /etc/systemd/system/seine-miner.service /etc/systemd/system/multi-user.target.wants/seine-miner.service
echo autostart-ok
