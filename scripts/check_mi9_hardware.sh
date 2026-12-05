#!/usr/bin/env bash
# Script di ispezione hardware per Mini PC MI9 (AMD Ryzen 5 7640HS) su Ubuntu Server.
# Eseguire sul server con: sudo bash scripts/check_mi9_hardware.sh

set -euo pipefail

echo "============================================================"
echo "  MI9 Mini PC - Audit Hardware Ubuntu Server"
echo "  Data: $(date -Iseconds)"
echo "============================================================"
echo

echo ">>> 1. CPU & Architettura"
lscpu | grep -E "Model name|Architecture|CPU\(s\)|Thread|Core|MHz|L2|L3" || true
echo

echo ">>> 2. Tipologia, Frequenza e Slot RAM (richiede sudo/dmidecode)"
if command -v dmidecode >/dev/null 2>&1; then
  sudo dmidecode -t memory | grep -E "Memory Device|Size:|Type:|Speed:|Configured Memory Speed:|Manufacturer:|Part Number:|Maximum Capacity:" || true
else
  echo "dmidecode non installato (installa con: sudo apt install dmidecode)"
  free -h
fi
echo

echo ">>> 3. Porte Ethernet e Link Speed"
ip -brief link show || true
for iface in $(ls /sys/class/net 2>/dev/null | grep -vE "^(lo|docker|br-|veth)"); do
  echo "--- Interfaccia: $iface ---"
  if command -v ethtool >/dev/null 2>&1; then
    sudo ethtool "$iface" 2>/dev/null | grep -E "Speed:|Duplex:|Link detected:|Supported link modes:" || true
  else
    cat "/sys/class/net/$iface/operstate" 2>/dev/null || true
    cat "/sys/class/net/$iface/speed" 2>/dev/null | xargs -I{} echo "Speed: {} Mb/s" || true
  fi
done
echo

echo ">>> 4. Connettività Wi-Fi / Bluetooth"
lspci | grep -iE "network|wireless|wi-fi|wifi|bluetooth" || echo "Nessun controller Wi-Fi PCIe rilevato"
lsusb | grep -iE "bluetooth|wireless|wifi|802\.11" || true
if command -v nmcli >/dev/null 2>&1; then
  nmcli device status || true
fi
echo

echo ">>> 5. Dischi, NVMe & Slot M.2"
lsblk -d -o NAME,MODEL,SIZE,ROTA,TRAN || true
echo "--- Controller NVMe / PCIe ---"
lspci | grep -iE "nvme|sata|storage" || true
if command -v dmidecode >/dev/null 2>&1; then
  echo "--- Slot di sistema (DMI Type 9) ---"
  sudo dmidecode -t slot | grep -E "Designation:|Type:|Current Usage:|Characteristics:" || true
fi
echo

echo ">>> 6. iGPU AMD Radeon 760M (/sys/class/drm)"
for card in /sys/class/drm/card*/device; do
  if [ -d "$card" ]; then
    echo "Device: $card"
    [ -f "$card/gpu_busy_percent" ] && echo "  gpu_busy_percent: $(cat "$card/gpu_busy_percent")%"
    [ -f "$card/mem_info_vram_used" ] && echo "  vram_used: $(cat "$card/mem_info_vram_used") bytes"
    [ -f "$card/mem_info_vram_total" ] && echo "  vram_total: $(cat "$card/mem_info_vram_total") bytes"
  fi
done
echo

echo ">>> 7. Sensori Temperatura"
if command -v sensors >/dev/null 2>&1; then
  sensors || true
else
  echo "lm-sensors non installato (installa con: sudo apt install lm-sensors)"
fi
echo "============================================================"
