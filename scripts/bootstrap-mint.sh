#!/usr/bin/env bash
set -euo pipefail

if (( EUID != 0 )); then
  echo "Run this script with sudo: sudo bash scripts/bootstrap-mint.sh" >&2
  exit 1
fi

project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
install_dir=/opt/ansible-personal
project_paths=(ansible.cfg site.yml inventory roles scripts README.md)

for path in "${project_paths[@]}"; do
  if [[ ! -e "$project_root/$path" ]]; then
    echo "Missing project path: $project_root/$path" >&2
    exit 1
  fi
done

if ! id ansible >/dev/null 2>&1; then
  if [[ ! -t 0 ]]; then
    echo "A terminal is required to set the new ansible user's password." >&2
    exit 1
  fi

  read -r -s -p "Password for the new ansible user: " password
  echo
  read -r -s -p "Confirm password: " password_confirmation
  echo
  if [[ -z "$password" || "$password" != "$password_confirmation" ]]; then
    echo "The password must be nonempty and both entries must match." >&2
    exit 1
  fi
fi

missing_packages=()
for package in ansible openssh-client rsync sudo; do
  if [[ "$(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null)" != installed ]]; then
    missing_packages+=("$package")
  fi
done

if (( ${#missing_packages[@]} )); then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y "${missing_packages[@]}"
fi

if ! id ansible >/dev/null 2>&1; then
  useradd --create-home --shell /bin/bash ansible
  if ! printf 'ansible:%s\n' "$password" | chpasswd; then
    unset password password_confirmation
    echo "Failed to set the ansible account password; set it with sudo passwd ansible." >&2
    exit 1
  fi
  unset password password_confirmation
fi

if ! id -nG ansible | tr ' ' '\n' | grep -Fxq sudo; then
  usermod --append --groups sudo ansible
fi

ansible_entry="$(getent passwd ansible)"
IFS=: read -r _ _ _ _ _ ansible_home _ <<< "$ansible_entry"
if [[ -z "$ansible_home" || ! -d "$ansible_home" ]]; then
  echo "The ansible user's home directory does not exist: $ansible_home" >&2
  exit 1
fi

ssh_dir="$ansible_home/.ssh"
ssh_key="$ssh_dir/ansible-personal"
if [[ ! -d "$ssh_dir" ]]; then
  runuser -u ansible -- mkdir -m 700 -- "$ssh_dir"
fi

if [[ -e "$ssh_key" || -L "$ssh_key" || -e "$ssh_key.pub" || -L "$ssh_key.pub" ]]; then
  if [[ ! -f "$ssh_key" || ! -f "$ssh_key.pub" ]]; then
    echo "An incomplete SSH key pair exists at $ssh_key; resolve it without overwriting the existing file." >&2
    exit 1
  fi
else
  if [[ ! -t 0 ]]; then
    echo "A terminal is required to create the ansible user's SSH key." >&2
    exit 1
  fi
  echo "Create a passphrase-protected SSH key for the ansible user."
  runuser -u ansible -- ssh-keygen -q -t ed25519 -f "$ssh_key"
fi

if runuser -u ansible -- ssh-keygen -y -P '' -f "$ssh_key" >/dev/null 2>&1; then
  echo "The SSH private key has no passphrase. Set one with:" >&2
  echo "  sudo -u ansible ssh-keygen -p -f \"$ssh_key\"" >&2
  exit 1
fi
runuser -u ansible -- ssh-keygen -l -f "$ssh_key.pub" >/dev/null

if [[ "$project_root" != "$install_dir" ]]; then
  ansible_group="$(id -gn ansible)"
  install -d -m 750 -o root -g "$ansible_group" "$install_dir"
  sources=()
  for path in "${project_paths[@]}"; do
    sources+=("$project_root/$path")
  done
  rsync --archive --checksum --chown="root:$ansible_group" \
    --chmod=Du=rwx,Dg=rx,Do=,Fu=rwX,Fg=rX,Fo= -- "${sources[@]}" "$install_dir/"
fi

echo "Ansible and the project are installed. The ansible user has sudo group membership."
echo "Ansible SSH public key (safe to share):"
cat -- "$ssh_key.pub"
