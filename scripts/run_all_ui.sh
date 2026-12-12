#!/bin/bash
# Part of ./run_all: opens the PULSE interfaces on the runs just made.
#
#   scripts/run_all_ui.sh RESULTS_DIR
#
#   - web interface (pulse web) on RESULTS_DIR, opened in the browser
#   - terminal UI (pulse replay) in a new terminal window next to this one
#   - this terminal keeps the web server and shows where everything is;
#     Ctrl-C stops it
#
# Needs uv (https://docs.astral.sh/uv/). Without it, or without a display,
# it prints the commands instead of failing: the verdict is already printed.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
results=$(realpath "$1")

if ! command -v uv >/dev/null; then
	cat <<'EOF'
  uv is not installed, so the interfaces are skipped. To get them:
    curl -LsSf https://astral.sh/uv/install.sh | sh     # then open a new shell
    ./run_all
EOF
	exit 0
fi
echo "  preparing the Python environment (uv sync, first time needs network)..."
if ! uv sync --quiet; then
	echo "  uv sync failed: interfaces skipped"
	exit 0
fi

# The most telling recording for the terminal UI: socket I/O shows the
# per-update syscalls; io-intensive (with --full) shows the slow fsync tail.
tui_rec=
for label in io-intensive-net-consumer market-data-unix-producer market-data-net-consumer; do
	for rec in "$results"/recordings/"$label"-*/; do
		[[ $(basename "$rec") =~ ^$label-[[:alnum:]]+$ ]] || continue
		grep -q '"complete"' "$rec/metadata.json" 2>/dev/null && tui_rec=${rec%/}
	done
	[ -n "$tui_rec" ] && break
done
if [ -z "$tui_rec" ]; then
	echo "  no complete recording in $results: interfaces skipped"
	exit 0
fi

# Web: the first free port from 8000, so a server already running is not hit.
port=8000
while (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; do port=$((port + 1)); done
url="http://127.0.0.1:$port/"
uv run pulse web --results "$results" --port "$port" >"$results/web.log" 2>&1 &
web=$!
trap 'kill "$web" 2>/dev/null; wait "$web" 2>/dev/null; echo; echo "  interfaces stopped"' EXIT
trap 'exit 0' INT TERM
for _ in $(seq 100); do
	(exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null && break
	kill -0 "$web" 2>/dev/null || { echo "  web interface failed, see $results/web.log"; exit 0; }
	sleep 0.1
done

graphical=0
[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && graphical=1
opened_browser=no
if [ $graphical = 1 ] && command -v xdg-open >/dev/null; then
	xdg-open "$url" >/dev/null 2>&1 && opened_browser=yes
fi

# Terminal UI next to this terminal: tmux pane, else a new terminal window.
tui_cmd="cd '$PWD' && uv run pulse replay '$tui_rec'"
tui_hold="$tui_cmd; echo; read -rp 'terminal UI closed, press Enter'"
tui_where="not opened (no display): run it yourself with  $tui_cmd"
if [ -n "${TMUX:-}" ]; then
	tmux split-window -h "$tui_hold" && tui_where="tmux pane on the right"
elif [ $graphical = 1 ]; then
	for term in gnome-terminal konsole xfce4-terminal x-terminal-emulator xterm; do
		command -v "$term" >/dev/null || continue
		case $term in
			gnome-terminal) "$term" --title "PULSE terminal UI" -- bash -c "$tui_hold" ;;
			*) "$term" -e bash -c "$tui_hold" ;;
		esac >/dev/null 2>&1 &
		tui_where="new $term window"
		break
	done
fi

cat <<EOF

  PULSE interfaces on your runs ($results)
    web interface   $url   (browser opened: $opened_browser)
    terminal UI     $tui_where
                    showing $(basename "$tui_rec"); keys are listed at the bottom, q quits
    other runs      uv run pulse replay $results/recordings/<run>

  Press Ctrl-C here to stop the web interface.
EOF
wait "$web"
