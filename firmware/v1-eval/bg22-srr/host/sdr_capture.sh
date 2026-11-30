#!/usr/bin/env bash
# Capture SRR air traffic with a HackRF for host/sdr_analyze.py.
#
#   host/sdr_capture.sh blue  [seconds] [out.cs8]     # 2471.49 MHz, 8 MS/s
#   host/sdr_capture.sh red   [seconds] [out.cs8]     # 2461.49 MHz, 8 MS/s
#   host/sdr_capture.sh both  [seconds] [out.cs8]     # red and blue at once, 16 MS/s
#
# Single colour: the HackRF is tuned 1 MHz *below* the channel so the DC spike
# does not sit on the signal; sdr_analyze.py mixes it back with --offset 1e6.
# Both: LO at 2465.49 MHz -> red at -4 MHz, blue at +6 MHz. The asymmetric
# placement keeps each channel's I/Q-imbalance image (mirrored around DC) off
# the other channel; analyse with sdr_analyze.py --dual (timeline of all frames
# on both colours, e.g. for the retry schedule).
# Punch during the capture (one punch = 6 frames, 3 per colour, unless an SRR
# dongle is ACKing nearby — unplug it).
set -euo pipefail
colour="${1:-blue}"; secs="${2:-10}"; out="${3:-/tmp/srr_${colour}.cs8}"
case "$colour" in
	blue) f=2471490000; FS=8000000;  OFF=1000000; BB="" ;;
	red)  f=2461490000; FS=8000000;  OFF=1000000; BB="" ;;
	both) f=2466490000; FS=16000000; OFF=1000000; BB="-b 14000000" ;;   # LO 2465.49 MHz
	*) echo "colour must be red|blue|both" >&2; exit 2 ;;
esac
# Gain: AMP=1 LNA=32 VGA=40 clipped (+2 dBFS) with a BSF8 ~1 m from the antenna;
# AMP=0 LNA=16 VGA=20 is a better start on the bench. Override via env.
AMP="${AMP:-0}"; LNA="${LNA:-16}"; VGA="${VGA:-20}"
hackrf_info >/dev/null 2>&1 || { echo "no HackRF found (hackrf_info)"; exit 1; }
echo "capturing $colour for ${secs}s, LO at $(( (f-OFF)/1000 )) kHz, ${FS} S/s, amp=$AMP lna=$LNA vga=$VGA -> $out ($((FS*2*secs/1000000)) MB)"
# shellcheck disable=SC2086
hackrf_transfer -r "$out" -f $((f-OFF)) -s $FS $BB -a "$AMP" -l "$LNA" -g "$VGA" -n $((FS*secs))
if [ "$colour" = both ]; then
	echo "analyse: python3 host/sdr_analyze.py $out --fs $FS --dual"
else
	echo "analyse: python3 host/sdr_analyze.py $out --fs $FS --offset $OFF --plot /tmp/srr_${colour}.png"
fi
