#!/usr/bin/env bash
# Throwaway Silo server + sample media for testing Granary (Linux, run as root).
#
#   tools/silo-test-server.sh            # build (first time) and start
#   tools/silo-test-server.sh stop
#
# Builds PostgreSQL 18 + pgvector and the Silo server from source, because
# the published Docker image and the PostgreSQL apt repo may not be
# reachable. Creates the account tester / Granary-Test-2026! with libraries
# "Movies" and "TV Shows" holding generated sample media:
#   Sample Film (2020)       Standard edition in 4K + 1080p, and a Director's Cut
#   Another Film (2019)      one 720p file
#   Multi Track Film (2018)  two audio tracks, an embedded and an external subtitle
#   Sample Show (2021)       two seasons
# NFO files give them TMDB ids, so Silo groups versions offline, and two
# films Rotten Tomatoes scores.
set -euo pipefail

WORK=${WORK:-/var/tmp/granary-silo}
SRC=$WORK/src
MEDIA=$WORK/media
PG=/opt/pg18
PGDATA=$WORK/pgdata
API=http://localhost:8080/api/v2
USER_NAME=tester
USER_PASS='Granary-Test-2026!'

if [ "${1:-}" = "stop" ]; then
  pkill -x silo || true
  su postgres -c "$PG/bin/pg_ctl -D $PGDATA stop" || true
  redis-cli shutdown nosave || true
  exit 0
fi

mkdir -p "$SRC" "$MEDIA"

# ---------------------------------------------------------------- toolchain
apt-get install -y -q flex bison libvips-dev ffmpeg redis-server >/dev/null

if [ ! -x $PG/bin/postgres ]; then
  git clone -q --depth 1 -b REL_18_STABLE https://github.com/postgres/postgres.git "$SRC/pg18"
  (cd "$SRC/pg18" && ./configure --prefix=$PG --without-readline --without-icu --without-zlib >/dev/null \
     && make -s -j"$(nproc)" >/dev/null && make -s install >/dev/null \
     && cd contrib && make -s -j"$(nproc)" >/dev/null && make -s install >/dev/null)
  git clone -q --depth 1 https://github.com/pgvector/pgvector.git "$SRC/pgvector"
  (cd "$SRC/pgvector" && make -s PG_CONFIG=$PG/bin/pg_config >/dev/null && make -s PG_CONFIG=$PG/bin/pg_config install >/dev/null)
fi

if [ ! -x "$WORK/silo" ]; then
  [ -d "$SRC/silo-server" ] || git clone -q --depth 1 https://github.com/Silo-Server/silo-server.git "$SRC/silo-server"
  (cd "$SRC/silo-server" && mkdir -p web/dist && printf '<!doctype html>\n' > web/dist/index.html \
     && GOTOOLCHAIN=auto go build -o "$WORK/silo" ./cmd/silo/)
fi

# ---------------------------------------------------------------- services
if [ ! -d "$PGDATA" ]; then
  mkdir -p "$PGDATA" && chown postgres "$PGDATA"
  su postgres -c "$PG/bin/initdb -D $PGDATA -U postgres -A trust >/dev/null"
fi
su postgres -c "$PG/bin/pg_ctl -D $PGDATA -l $PGDATA/log -o '-p 5432 -k /tmp' start" >/dev/null || true
sleep 2
$PG/bin/psql -h localhost -U postgres -tqc "SELECT 1 FROM pg_roles WHERE rolname='silo'" | grep -q 1 \
  || $PG/bin/psql -h localhost -U postgres -q -c "CREATE USER silo WITH PASSWORD 'silo' SUPERUSER;" -c "CREATE DATABASE silo OWNER silo;"
redis-cli ping >/dev/null 2>&1 || redis-server --daemonize yes >/dev/null

[ -f "$WORK/secret" ] || openssl rand -base64 48 > "$WORK/secret"
if ! curl -sf -m2 $API/auth/providers >/dev/null; then
  (cd "$WORK" && SECRET_KEY="$(cat secret)" DATABASE_URL='postgres://silo:silo@localhost:5432/silo?sslmode=disable' \
     REDIS_URL='redis://localhost:6379' SILO_SKIP_BACKUP_BEFORE_MIGRATE=true PORT=8080 SILO_SHUTDOWN_DELAY=0 \
     PATH=$PG/bin:$PATH nohup ./silo > server.log 2>&1 &) </dev/null >/dev/null 2>&1
  for _ in $(seq 1 60); do curl -sf -m2 $API/auth/providers >/dev/null && break; sleep 3; done
fi

# ---------------------------------------------------------------- sample media
gen() { # file size seconds tone
  [ -f "$1" ] || ffmpeg -loglevel error -y -f lavfi -i "testsrc2=size=$2:rate=24" -f lavfi -i "sine=frequency=$4:sample_rate=48000" \
    -t "$3" -c:v libx264 -preset ultrafast -crf 35 -c:a aac -b:a 64k -metadata:s:a:0 language=eng "$1"
}
nfo_movie() { # dir title year tmdb [rt-critics rt-audience imdb tmdb]
  local rt=""
  [ -n "${5:-}" ] && rt="<ratings><rating name=\"tomatometerallcritics\" max=\"100\"><value>$5</value><votes>250</votes></rating><rating name=\"tomatometerallaudience\" max=\"100\"><value>$6</value><votes>5000</votes></rating><rating name=\"imdb\" max=\"10\" default=\"true\"><value>$7</value><votes>12000</votes></rating><rating name=\"themoviedb\" max=\"10\"><value>$8</value><votes>800</votes></rating></ratings>"
  cat > "$1/movie.nfo" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<movie><title>$2</title><year>$3</year><plot>Sample film for Granary tests.</plot><genre>Drama</genre><genre>Test</genre><mpaa>PG-13</mpaa><premiered>$3-05-01</premiered><uniqueid type="tmdb" default="true">$4</uniqueid>$rt</movie>
EOF
}
S="$MEDIA/movies/Sample Film (2020)"; A="$MEDIA/movies/Another Film (2019)"; T="$MEDIA/movies/Multi Track Film (2018)"
TV="$MEDIA/tv/Sample Show (2021)"
mkdir -p "$S" "$A" "$T" "$TV/Season 01" "$TV/Season 02"
gen "$S/Sample Film (2020) - 2160p.mkv" 3840x2160 30 440
gen "$S/Sample Film (2020) - 1080p.mkv" 1920x1080 30 440
gen "$S/Sample Film (2020) {edition-Director's Cut} - 1080p.mkv" 1920x1080 45 660
gen "$A/Another Film (2019).mp4" 1280x720 25 330
nfo_movie "$S" "Sample Film" 2020 900001 87 92 7.8 7.25    # Rotten Tomatoes fresh, liked; IMDb, TMDB
nfo_movie "$A" "Another Film" 2019 900002 45 30 5.1 4.95    # rotten, disliked
if [ ! -f "$T/Multi Track Film (2018).mkv" ]; then
  printf '1\n00:00:01,000 --> 00:00:05,000\nHello from an external subtitle\n' > "$T/Multi Track Film (2018).en.srt"
  printf '1\n00:00:01,000 --> 00:00:05,000\nEmbedded English\n' > "$WORK/emb.srt"
  ffmpeg -loglevel error -y -f lavfi -i "testsrc2=size=1920x1080:rate=24" -f lavfi -i "sine=frequency=300:sample_rate=48000" \
    -f lavfi -i "sine=frequency=600:sample_rate=48000" -i "$WORK/emb.srt" -t 30 -map 0 -map 1 -map 2 -map 3 \
    -c:v libx264 -preset ultrafast -crf 35 -c:a:0 ac3 -ac:a:0 6 -c:a:1 aac -c:s srt \
    -metadata:s:a:0 language=eng -metadata:s:a:1 language=fra -metadata:s:s:0 language=eng "$T/Multi Track Film (2018).mkv"
fi
nfo_movie "$T" "Multi Track Film" 2018 900004
P="$MEDIA/movies/Pcm Film (2015)"; mkdir -p "$P"
[ -f "$P/Pcm Film (2015).mkv" ] || ffmpeg -loglevel error -y -f lavfi -i "testsrc2=size=1920x1080:rate=24" \
  -f lavfi -i "sine=frequency=350:sample_rate=48000" -t 20 -c:v libx264 -preset ultrafast -crf 35 \
  -c:a pcm_s24le -metadata:s:a:0 language=eng "$P/Pcm Film (2015).mkv"
nfo_movie "$P" "Pcm Film" 2015 900005
cat > "$TV/tvshow.nfo" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<tvshow><title>Sample Show</title><year>2021</year><plot>A sample series.</plot><genre>Comedy</genre><uniqueid type="tmdb" default="true">900003</uniqueid><uniqueid type="tvdb">900003</uniqueid><ratings><rating name="imdb" max="10" default="true"><value>8.4</value><votes>9000</votes></rating></ratings></tvshow>
EOF
# Episode ratings: IMDb and TMDB for season 1, TMDB only for season 2.
for se in "1 1 8.1 7.95" "1 2 7.6 7.25" "2 1 - 6.9"; do
  set -- $se
  f="$TV/Season 0$1/Sample Show (2021) - S0$1E0$2"
  gen "$f.mkv" 1280x720 20 $((500 + 20 * $2 + 20 * $1))
  r="<ratings>"
  [ "$3" != "-" ] && r="$r<rating name=\"imdb\" max=\"10\" default=\"true\"><value>$3</value><votes>500</votes></rating>"
  r="$r<rating name=\"themoviedb\" max=\"10\"><value>$4</value><votes>40</votes></rating></ratings>"
  printf '<?xml version="1.0" encoding="UTF-8"?>\n<episodedetails><title>Episode %s of Season %s</title><season>%s</season><episode>%s</episode><aired>2021-0%s-1%s</aired>%s</episodedetails>\n' "$2" "$1" "$1" "$2" "$1" "$2" "$r" > "$f.nfo"
done

art() { # file colour size
  [ -f "$1" ] || ffmpeg -loglevel error -y -f lavfi -i "color=c=$2:s=$3" -frames:v 1 "$1"
}
for d in "$S:darkred" "$A:darkblue" "$T:purple" "$TV:darkgreen"; do
  art "${d%:*}/poster.jpg" "${d##*:}" 600x900
  art "${d%:*}/fanart.jpg" "${d##*:}" 1920x1080
done

# ---------------------------------------------------------------- account + libraries
json() { python3 -c "import json,sys; print(json.load(sys.stdin)$1)"; }
if curl -s $API/auth/setup/status 2>/dev/null | grep -q '"setup_required":true' || ! curl -sf -X POST $API/auth/login \
     -H 'Content-Type: application/json' -d "{\"username\":\"$USER_NAME\",\"password\":\"$USER_PASS\"}" >/dev/null; then
  curl -sf -X POST $API/auth/setup -H 'Content-Type: application/json' \
    -d "{\"username\":\"$USER_NAME\",\"password\":\"$USER_PASS\",\"email\":\"tester@example.test\",\"create_default_profile\":true,\"default_profile_name\":\"Tester\"}" >/dev/null
fi
TOKEN=$(curl -sf -X POST $API/auth/login -H 'Content-Type: application/json' \
  -d "{\"username\":\"$USER_NAME\",\"password\":\"$USER_PASS\"}" | json '["access_token"]')
AUTH="Authorization: Bearer $TOKEN"
if ! curl -sf $API/libraries -H "$AUTH" | grep -q '"Movies"'; then
  curl -sf -X POST $API/libraries -H "$AUTH" -H 'Content-Type: application/json' \
    -d "{\"name\":\"Movies\",\"type\":\"movie\",\"paths\":[\"$MEDIA/movies\"]}" >/dev/null
  curl -sf -X POST $API/libraries -H "$AUTH" -H 'Content-Type: application/json' \
    -d "{\"name\":\"TV Shows\",\"type\":\"tv\",\"paths\":[\"$MEDIA/tv\"]}" >/dev/null
fi
# A non-admin account too: Silo hides some details (e.g. file-name subtitle
# titles) from them and limits their simultaneous streams.
curl -s -X POST $API/admin/users -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"username":"friend","password":"Friend-Test-2026!","email":"friend@example.test","create_default_profile":true,"default_profile_name":"Friend","role":"user"}' >/dev/null || true
# Downloads (off by default in Silo), including converted ones.
ETAG=$(curl -sf -D - -o /dev/null $API/admin/settings -H "$AUTH" | tr -d '\r' | sed -n 's/^[Ee][Tt]ag: //p')
curl -s -X PUT $API/admin/settings -H "$AUTH" -H "If-Match: $ETAG" -H 'Content-Type: application/json' \
  -d '{"values":{"download.enabled":"true","download.transcode_enabled":"true"}}' >/dev/null || true
# Rotten Tomatoes scores (from the NFO files) shown to clients: off by default.
ETAG=$(curl -sf -D - -o /dev/null $API/admin/settings -H "$AUTH" | tr -d '\r' | sed -n 's/^[Ee][Tt]ag: //p')
curl -s -X PUT $API/admin/settings -H "$AUTH" -H "If-Match: $ETAG" -H 'Content-Type: application/json' \
  -d '{"values":{"catalog.extra_rating_sources":"rt_critic,rt_audience"}}' >/dev/null || true
for id in $(curl -sf $API/libraries -H "$AUTH" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(" ".join(l["id"] for l in (d["items"] if isinstance(d,dict) else d)))'); do
  curl -sf -X POST $API/scan -H "$AUTH" -H 'Content-Type: application/json' -d "{\"library_id\":\"$id\"}" >/dev/null
done
sleep 20
echo "Silo test server ready on http://localhost:8080 (user $USER_NAME / $USER_PASS)"
