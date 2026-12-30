#!/usr/bin/env bash
# Datakrator – the Firebird servers of the tests on Linux (GitHub Actions, ubuntu-24.04; also by hand, as root):
#   Firebird 3  the package of the distribution (firebird3.0-server), port 3050, /var/lib/firebird/data/dbw.fdb, dbw2.fdb
#   Firebird 4  the official tarball in $PREFIX/fb4, port ${PORT4}, $DATA/fb4/dbw.fdb
#   Firebird 5  the official tarball in $PREFIX/fb5, port ${PORT5}, $DATA/fb5/dbw.fdb
#   Firebird 2.5 embedded (no server) in $PREFIX/fb25 – for the upgrade of old files (ODS 11); it asks for
#               libncurses.so.5, which the distributions no longer have: a small stand-in is built (gcc) – tests only
# SYSDBA / masterkey everywhere. Only the official packages (github.com/FirebirdSQL/firebird/releases).
#
#   sudo bash tools/ci/setup-firebird-linux.sh
#   sudo FB3=0 PREFIX=/tmp/x DATA=/tmp/y PORT4=3064 PORT5=3065 bash tools/ci/setup-firebird-linux.sh   (FB 4 / 5 only)
set -euo pipefail

FB3=${FB3:-1}
FB45=${FB45:-1}
FB25=${FB25:-1}
PREFIX=${PREFIX:-/opt}
DATA=${DATA:-/var/lib}
PORT4=${PORT4:-3054}
PORT5=${PORT5:-3055}
CACHE=${CACHE:-/tmp/fb-downloads}
FB4_URL=${FB4_URL:-https://github.com/FirebirdSQL/firebird/releases/download/v4.0.5/Firebird-4.0.5.3140-0.amd64.tar.gz}
FB5_URL=${FB5_URL:-https://github.com/FirebirdSQL/firebird/releases/download/v5.0.4/Firebird-5.0.4.1812-0-linux-x64.tar.gz}
FB25_URL=${FB25_URL:-https://github.com/FirebirdSQL/firebird/releases/download/R2_5_9/FirebirdCS-2.5.9.27139-0.amd64.tar.gz}
PASS=masterkey

wait_port() {
  for _ in $(seq 1 60); do
    if (echo > "/dev/tcp/127.0.0.1/$1") 2>/dev/null; then return 0; fi
    sleep 1
  done
  echo "Port $1 does not answer on 127.0.0.1" >&2
  if (echo > "/dev/tcp/::1/$1") 2>/dev/null; then echo "  … but on ::1 (IPv6) it does" >&2; fi
  return 1
}

# what went wrong with a server that does not answer (in the log of the job)
diagnose() {
  echo "::group::Firebird $1 – why it does not answer"
  (ss -ltnp 2>/dev/null || netstat -ltnp 2>/dev/null) | grep -E "305[0-9]|fb|firebird" || echo "(nothing listens on 305x)"
  systemctl status "$2" --no-pager 2>/dev/null | tail -20 || true
  journalctl -u "$2" --no-pager -n 40 2>/dev/null || true
  for f in /var/log/firebird/*.log "$3"; do [ -f "$f" ] && { echo "--- $f"; tail -40 "$f"; }; done
  grep -nE "^(RemoteBindAddress|RemoteServicePort|IPv6V6Only)" /etc/firebird/3.0/firebird.conf 2>/dev/null || true
  grep -n localhost /etc/hosts || true
  echo "::endgroup::"
}

# ------------------------------------------------------------------ Firebird 3 (the distribution)
if [ "$FB3" = "1" ]; then
  echo "firebird3.0-server shared/firebird/enabled boolean true" | debconf-set-selections
  echo "firebird3.0-server shared/firebird/sysdba_password/first_install password $PASS" | debconf-set-selections
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q firebird3.0-server firebird3.0-utils libtommath1 > /dev/null
  # Ubuntu's firebird.conf has "RemoteBindAddress = localhost": where /etc/hosts gives localhost also as ::1 (the
  # runners of GitHub), the server may listen on ::1 only and 127.0.0.1 gets no answer – the tests: 127.0.0.1
  conf=/etc/firebird/3.0/firebird.conf
  sed -i -E 's/^[[:space:]]*RemoteBindAddress[[:space:]]*=.*/RemoteBindAddress = 127.0.0.1/' "$conf"
  grep -q '^RemoteBindAddress' "$conf" || echo 'RemoteBindAddress = 127.0.0.1' >> "$conf"
  if [ -d /run/systemd/system ]; then
    systemctl restart firebird3.0 || true
  else
    service firebird3.0 restart || service firebird3.0 start || true
  fi
  if ! wait_port 3050; then
    diagnose 3 firebird3.0 ""
    # one more way: the guard of the server by hand, as its user (as the service does it)
    mkdir -p /run/firebird3.0 && chown firebird:firebird /run/firebird3.0
    su -s /bin/sh firebird -c "/usr/sbin/fbguard -daemon -forever" || true
    wait_port 3050 || { diagnose 3 firebird3.0 ""; exit 1; }
  fi
  # (the password from debconf – if the package made its own one, it is in SYSDBA.password: set ours with it)
  svc=localhost/3050:service_mgr
  if ! fbsvcmgr $svc -user SYSDBA -password $PASS -action_display_user -sec_username SYSDBA > /dev/null 2>&1; then
    # shellcheck disable=SC1091
    cur=$(. /etc/firebird/3.0/SYSDBA.password && echo "$ISC_PASSWORD")
    fbsvcmgr $svc -user SYSDBA -password "$cur" -action_modify_user -sec_username SYSDBA -sec_password $PASS
  fi
  mkdir -p /var/lib/firebird/data
  chown firebird:firebird /var/lib/firebird/data
  chmod 770 /var/lib/firebird/data
  for db in dbw dbw2; do
    f=/var/lib/firebird/data/$db.fdb
    [ -f "$f" ] || echo "CREATE DATABASE 'localhost/3050:$f' USER 'SYSDBA' PASSWORD '$PASS' DEFAULT CHARACTER SET UTF8;" | isql-fb -q
  done
  out=$(echo 'show version;' | isql-fb -q -user SYSDBA -password $PASS localhost/3050:/var/lib/firebird/data/dbw.fdb 2>&1 || true)
  echo "Firebird 3: $(grep -i 'server version' <<< "$out" | head -1)"
fi

# ------------------------------------------------------------------ Firebird 4 and 5 (the tarballs)
mkdir -p "$CACHE"
for v in $( [ "$FB45" = "1" ] && echo 4 5 ); do
  url_var="FB${v}_URL"; url=${!url_var}
  port_var="PORT${v}"; port=${!port_var}
  dir="$PREFIX/fb$v"
  tgz="$CACHE/$(basename "$url")"
  [ -f "$tgz" ] || curl -fsSL --retry 3 -o "$tgz" "$url"
  rm -rf "$dir" "$CACHE/x$v"
  mkdir -p "$dir" "$CACHE/x$v"
  tar xzf "$tgz" -C "$CACHE/x$v"
  tar xzf "$CACHE"/x$v/*/buildroot.tar.gz -C "$CACHE/x$v"
  cp -a "$CACHE/x$v/opt/firebird/." "$dir/"
  chmod -R a+rX "$dir"            # (some folders of the tarball are root's only: the tests run as an ordinary user)
  # Firebird 4 asks for libtommath.so.0, the distributions have libtommath.so.1 (the same library)
  libs=$(ldconfig -p)
  if [ "$v" = "4" ] && ! grep -q "libtommath.so.0" <<< "$libs"; then
    sys=$(awk '/libtommath.so.1 /{print $NF; exit}' <<< "$libs")
    [ -n "$sys" ] && ln -sf "$sys" "$dir/lib/libtommath.so.0"
  fi
  cat >> "$dir/firebird.conf" <<EOF

# Datakrator – the test server
RemoteServicePort = $port
ServerMode = Super
IpcName = FIREBIRD$v
AuthServer = Srp256, Srp
UserManager = Srp
WireCrypt = Enabled
EOF
  export_env="FIREBIRD=$dir FIREBIRD_LOCK=/tmp/fb${v}lock-$port LD_LIBRARY_PATH=$dir/lib"
  sec=$(ls "$dir"/security*.fdb | head -1)
  echo "CREATE OR ALTER USER SYSDBA PASSWORD '$PASS' USING PLUGIN Srp; COMMIT;" | env $export_env "$dir/bin/isql" -q -user SYSDBA "$sec"
  (env $export_env setsid nohup "$dir/bin/firebird" > "/tmp/fb$v-$port.log" 2>&1 &)
  wait_port "$port" || { diagnose "$v" none "/tmp/fb$v-$port.log"; tail -40 "$dir/firebird.log" 2>/dev/null; exit 1; }
  mkdir -p "$DATA/fb$v"
  chmod 777 "$DATA/fb$v"
  f="$DATA/fb$v/dbw.fdb"
  rm -f "$f"
  echo "CREATE DATABASE 'localhost/$port:$f' USER 'SYSDBA' PASSWORD '$PASS' DEFAULT CHARACTER SET UTF8;" | env $export_env "$dir/bin/isql" -q
  ver=$(echo "SELECT rdb\$get_context('SYSTEM','ENGINE_VERSION') FROM rdb\$database;" | env $export_env "$dir/bin/isql" -q -user SYSDBA -password $PASS "localhost/$port:$f" | awk 'NF{l=$NF} END{print l}')
  echo "Firebird $v: port $port, $f – engine $ver"
done

# ------------------------------------------------------------------ Firebird 2.5 embedded (the tarball, no server)
if [ "$FB25" = "1" ]; then
  dir="$PREFIX/fb25"
  tgz="$CACHE/$(basename "$FB25_URL")"
  [ -f "$tgz" ] || curl -fsSL --retry 3 -o "$tgz" "$FB25_URL"
  rm -rf "$dir" "$CACHE/x25"
  mkdir -p "$dir" "$CACHE/x25"
  tar xzf "$tgz" -C "$CACHE/x25"
  tar xzf "$CACHE"/x25/*/buildroot.tar.gz -C "$CACHE/x25"
  cp -a "$CACHE/x25/opt/firebird/." "$dir/"
  cat > "$CACHE/ncstub.c" <<'STUB'
/* libncurses.so.5 for the tests: Firebird 2.5 asks for it, but only isql uses five terminal calls - "no terminal" */
int tgetent(char *bp, const char *name) { (void)bp; (void)name; return 0; }
int tgetflag(const char *id) { (void)id; return 0; }
int tgetnum(const char *id) { (void)id; return -1; }
char *tgetstr(const char *id, char **area) { (void)id; (void)area; return 0; }
int tputs(const char *str, int affcnt, int (*putc)(int)) { (void)affcnt; if (str && putc) while (*str) putc(*str++); return 0; }
STUB
  gcc -shared -fPIC -Wl,-soname,libncurses.so.5 -o "$dir/lib/libncurses.so.5" "$CACHE/ncstub.c"
  chmod -R a+rX "$dir"
  # the embedded Firebird 2.5 (POSIX) opens its password database for writing too – the tests: an ordinary user
  chmod a+rw "$dir/security2.fdb"
  echo "Firebird 2.5: $(env FIREBIRD="$dir" LD_LIBRARY_PATH="$dir/lib" "$dir/bin/gbak" -z 2>&1 | head -1)"
fi
