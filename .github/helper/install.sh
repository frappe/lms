#!/bin/bash

# Backend-only CI bench: framework + payments, no frontend assets, external
# MariaDB. Supports INSTALL_STAGE=bench|site|all for caching.
#
# Expects from the caller: FRAPPE_BRANCH, SITE.

set -eo pipefail

INSTALL_STAGE="${INSTALL_STAGE:-all}"
FRAPPE_BRANCH="${FRAPPE_BRANCH:-develop}"
SITE="${SITE:-frappe.local}"
BENCH_NAME="frappe-bench"
BENCH_PATH="$HOME/pilot/benches/$BENCH_NAME"
DB_HOST="127.0.0.1"
DB_PORT="3306"
DB_ROOT_PASSWORD="root"

export PATH="$HOME/pilot/bin:$HOME/.local/bin:$PATH"
if [ -n "${GITHUB_PATH:-}" ]; then
  printf '%s\n' "$HOME/pilot/bin" "$HOME/.local/bin" >> "$GITHUB_PATH"
fi

if [ "$INSTALL_STAGE" = "all" ] || [ "$INSTALL_STAGE" = "bench" ]; then
  if [ "${BENCH_HIT:-false}" = "true" ] && [ -d "$BENCH_PATH/env" ] && [ -d "$BENCH_PATH/apps/lms" ]; then
    cd "$BENCH_PATH"
    git -C apps/lms fetch --no-tags --depth 1 "${GITHUB_WORKSPACE}" HEAD
    git -C apps/lms checkout -f FETCH_HEAD
    git -C apps/lms clean -fdx
    # The system packages Pilot's installer adds on a fresh bench; the cached bench skips it.
    missing_pkgs=()
    command -v crontab >/dev/null 2>&1 || missing_pkgs+=(cron)
    command -v file >/dev/null 2>&1 || missing_pkgs+=(file)
    command -v rg >/dev/null 2>&1 || missing_pkgs+=(ripgrep)
    command -v redis-server >/dev/null 2>&1 || missing_pkgs+=(redis-server)
    command -v mariadb >/dev/null 2>&1 || missing_pkgs+=(mariadb-client)
    ldconfig -p | grep -q libmariadb.so.3 || missing_pkgs+=(libmariadb3)
    if [ "${#missing_pkgs[@]}" -gt 0 ]; then
      sudo apt-get update -qq && sudo apt-get install -y -qq --no-install-recommends "${missing_pkgs[@]}"
    fi
    command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | sh
  else
    curl -fsSL "https://raw.githubusercontent.com/frappe/pilot/develop/install.sh" | sh -s -- --ci

    pilot new "$BENCH_NAME" --frappe-branch "$FRAPPE_BRANCH"
    pilot -b "$BENCH_NAME" set-bench-config admin_allow_site_to_pilot_communication false
    pilot -b "$BENCH_NAME" set-bench-config mariadb_existing true
    pilot -b "$BENCH_NAME" set-bench-config mariadb_host "$DB_HOST"
    pilot -b "$BENCH_NAME" set-bench-config mariadb_port "$DB_PORT"
    pilot -b "$BENCH_NAME" set-bench-config mariadb_admin_user root
    pilot -b "$BENCH_NAME" set-bench-config mariadb_password "$DB_ROOT_PASSWORD"
    pilot -b "$BENCH_NAME" init --skip-frontend

    cd "$BENCH_PATH"
    uv pip install --python env/bin/python -e "apps/frappe[test]"
    pilot get-app https://github.com/frappe/payments --skip-assets
    pilot get-app "${GITHUB_WORKSPACE}" --branch "${GITHUB_SHA}" --skip-assets
  fi

  printf '[client]\nskip-ssl\n' > ~/.my.cnf
  # Pilot and Frappe Cloud turn innodb_snapshot_isolation off; MariaDB 11.8 has it on.
  mariadb --host "$DB_HOST" --port "$DB_PORT" -u root -p"$DB_ROOT_PASSWORD" -e "SET GLOBAL character_set_server = 'utf8mb4'; SET GLOBAL collation_server = 'utf8mb4_unicode_ci'; SET GLOBAL innodb_flush_log_at_trx_commit = 0; SET GLOBAL sync_binlog = 0; SET GLOBAL innodb_snapshot_isolation = OFF"

  [ "$INSTALL_STAGE" = "bench" ] && exit 0
fi

cd "$BENCH_PATH"
mkdir -p sites/assets
[ -f sites/assets/assets.json ] || echo '{}' > sites/assets/assets.json

jq --arg pwd "$DB_ROOT_PASSWORD" '. + {root_login: "root", root_password: $pwd}' \
  sites/common_site_config.json > "${RUNNER_TEMP:-/tmp}/common_site_config.json"
mv "${RUNNER_TEMP:-/tmp}/common_site_config.json" sites/common_site_config.json

pilot -b "$BENCH_NAME" start > "${RUNNER_TEMP:-/tmp}/pilot.log" 2>&1 &
curl --fail --silent --show-error --retry 30 --retry-connrefused --retry-delay 1 \
  http://127.0.0.1:7000/api/v1/health

snapshot_dir="/home/runner/.cache/lms-mariadb-site"
if [ "${SITE_HIT:-false}" = "true" ] && [ -f "$snapshot_dir/dump.sql" ] && [ -d "$snapshot_dir/$SITE" ]; then
  rm -rf "sites/$SITE"
  cp -a "$snapshot_dir/$SITE" "sites/$SITE"
  db_name=$(jq -r '.db_name' "sites/$SITE/site_config.json")
  db_pass=$(jq -r '.db_password' "sites/$SITE/site_config.json")
  mariadb --host "$DB_HOST" --port "$DB_PORT" -u root -p"$DB_ROOT_PASSWORD" -e "CREATE DATABASE IF NOT EXISTS \`${db_name}\`; CREATE USER IF NOT EXISTS '${db_name}'@'%' IDENTIFIED BY '${db_pass}'; GRANT ALL PRIVILEGES ON \`${db_name}\`.* TO '${db_name}'@'%'; FLUSH PRIVILEGES;"
  mariadb --host "$DB_HOST" --port "$DB_PORT" -u root -p"$DB_ROOT_PASSWORD" "$db_name" < "$snapshot_dir/dump.sql"
  pilot frappe --site "$SITE" migrate
else
  pilot new-site "$SITE" --admin-password admin --apps frappe payments lms --skip-assets
  jq '. + {allow_tests: true}' \
    "sites/$SITE/site_config.json" > "${RUNNER_TEMP:-/tmp}/site_config.json"
  mv "${RUNNER_TEMP:-/tmp}/site_config.json" "sites/$SITE/site_config.json"
  db_name=$(jq -r '.db_name' "sites/$SITE/site_config.json")
  rm -rf "$snapshot_dir"
  mkdir -p "$snapshot_dir"
  cp -a "sites/$SITE" "$snapshot_dir/$SITE"
  mariadb-dump --host "$DB_HOST" --port "$DB_PORT" -u root -p"$DB_ROOT_PASSWORD" --single-transaction "$db_name" > "$snapshot_dir/dump.sql"
fi
