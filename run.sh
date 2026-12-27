#!/bin/bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="$ROOT_DIR/.env"

if [ -f "$ENV_FILE" ]; then
  # Export only the credentials required by Ansible.
  . "$ENV_FILE"
  export ANSIBLE_VAULT_PASSWORD ANSIBLE_SSH_PASSWORD
fi

cd "$ROOT_DIR/ansible"
cmd=(ansible-playbook -i inventory.ini deploy.yml workers.yml samba.yml our-new-home.yml maintenance.yml)

if [[ -n ${ANSIBLE_VAULT_PASSWORD:-} ]]; then
  cmd+=(--vault-password-file "$ROOT_DIR/ansible/vault-password")
fi
if [[ -n ${ANSIBLE_SSH_PASSWORD:-} ]]; then
  cmd+=(-e "ansible_become_password={{ lookup('env', 'ANSIBLE_SSH_PASSWORD') }}")
else
  cmd+=(--ask-become-pass)
fi
"${cmd[@]}" "$@"
