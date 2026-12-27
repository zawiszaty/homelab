#!/bin/bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"


if [ -f "$ROOT_DIR/.env" ]; then
  # Export only the credentials required by Ansible.
  . "$ROOT_DIR/.env"
  export ANSIBLE_VAULT_PASSWORD ANSIBLE_SSH_PASSWORD
fi

cmd=(ansible-playbook -i "$ROOT_DIR/ansible/inventory.ini" "$ROOT_DIR/ansible/our-new-home.yml")

if [[ -n ${ANSIBLE_VAULT_PASSWORD:-} ]]; then
  cmd+=(--vault-password-file "$ROOT_DIR/ansible/vault-password")
fi
if [[ -n ${ANSIBLE_SSH_PASSWORD:-} ]]; then
  cmd+=(-e "ansible_become_password={{ lookup('env', 'ANSIBLE_SSH_PASSWORD') }}")
else
  cmd+=(--ask-become-pass)
fi
"${cmd[@]}" "$@"
