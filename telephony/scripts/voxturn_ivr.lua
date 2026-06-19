-- Voxturn Phase 3 — telephony IVR turn loop.
--
-- Flow per call:
--   answer -> play greeting -> loop { beep, record one turn (silence-stop),
--   GET the backend /telephony/turn-file, play the returned reply WAV }.
-- Reuses the entire Phase 2 pipeline (STT -> chat -> Piper TTS).
--
-- The FreeSWITCH image is busybox-based (no curl, wget can't do HTTPS/multipart),
-- so audio is exchanged via a shared volume and a plain-HTTP GET trigger:
--   /shared        <-> host telephony/shared  (recordings + replies)
--   /voxturn-sounds <-> host telephony/sounds  (greeting)

local BACKEND           = "http://127.0.0.1:8000/telephony/turn-file"
local GREETING          = "/voxturn-sounds/greeting_en.wav"
local SHARED            = "/shared"
local MAX_TURNS         = 10
local MAX_RECORD_SECS   = 15
local SILENCE_THRESHOLD = 500   -- energy below this counts as silence
local SILENCE_SECS      = 2     -- stop recording after this much trailing silence

session:answer()
session:setAutoHangup(false)
session:streamFile(GREETING)

-- The call UUID is the session id (stable across all turns of this call) so the
-- backend keeps multi-turn memory; the caller-id number lets it look up orders
-- without the caller reading out their phone number.
local session_id = session:get_uuid()
local caller     = session:getVariable("caller_id_number") or ""

-- URL-encode a value for safe use in the query string.
local function urlencode(s)
  return (tostring(s):gsub("[^%w%-_%.~]", function(c)
    return string.format("%%%02X", string.byte(c))
  end))
end

for turn = 1, MAX_TURNS do
  if not session:ready() then break end

  local tag       = session_id .. "_" .. turn
  local infile    = "in_" .. tag .. ".wav"
  local replyfile = "reply_" .. tag .. ".wav"
  local inpath    = SHARED .. "/" .. infile
  local replypath = SHARED .. "/" .. replyfile

  -- Short beep, then record one caller turn (stops on trailing silence).
  session:streamFile("tone_stream://%(200,0,800)")
  session:recordFile(inpath, MAX_RECORD_SECS, SILENCE_THRESHOLD, SILENCE_SECS)

  if not session:ready() then break end

  -- Trigger the backend to process the recording and write the reply WAV,
  -- passing the session id and caller number for memory + caller-id lookup.
  local url = string.format(
    "%s?infile=%s&replyfile=%s&session_id=%s&caller=%s",
    BACKEND, infile, replyfile, urlencode(session_id), urlencode(caller)
  )
  freeswitch.consoleLog("INFO", "voxturn IVR turn " .. turn .. " -> " .. url .. "\n")
  -- NOTE: this busybox wget does NOT support `-T` (timeout) and SEGFAULTS on it.
  -- Use the external `timeout` command for the cap, `-O -` to stdout (discarded).
  os.execute(string.format("timeout 90 wget -q -O - '%s' >/dev/null 2>&1", url))

  -- Play the reply if the backend produced one.
  local reply = io.open(replypath, "r")
  if reply then
    reply:close()
    freeswitch.consoleLog("INFO", "voxturn IVR turn " .. turn .. " playing reply " .. replyfile .. "\n")
    session:streamFile(replypath)
    os.remove(replypath)
  else
    freeswitch.consoleLog("WARNING", "voxturn IVR turn " .. turn .. " no reply file produced\n")
  end

  os.remove(inpath)
end

if session:ready() then
  session:hangup()
end
