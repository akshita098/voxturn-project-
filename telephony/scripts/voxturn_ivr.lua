-- Voxturn Phase 3 — telephony IVR turn loop.
--
-- Flow per call:
--   answer -> play greeting -> loop { record one turn (silence-stop),
--   GET the backend /telephony/turn-file, play the returned reply WAV }.
-- No beep between turns — it should feel like a natural support conversation.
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
local MAX_RECORD_SECS   = 10    -- allow a slightly longer question
local SILENCE_THRESHOLD = 256   -- energy below this counts as silence (lower = captures quieter speech)
-- Trailing silence that ends a turn. Kept short so replies feel snappy/natural.
-- A silent caller's recording ends after ~this long with no speech; the backend
-- then returns a spoken re-prompt (and counts it toward the 3 Order-ID attempts),
-- so the caller is gently asked again instead of sitting in dead air.
local SILENCE_SECS      = 2
-- After the greeting, give the caller a longer window (5s) to begin their query.
local FIRST_SILENCE_SECS = 5
-- Set of short "please wait" fillers; one is picked at random each turn so the
-- caller doesn't hear the same line repeatedly. Must match telephony_service.FILLER_PATHS.
local FILLERS = {
  "/voxturn-sounds/filler_en_1.wav",
  "/voxturn-sounds/filler_en_2.wav",
  "/voxturn-sounds/filler_en_3.wav",
  "/voxturn-sounds/filler_en_4.wav",
}
math.randomseed(os.time())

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

  -- Record one caller turn (stops on trailing silence). No beep — natural turn-taking.
  -- First turn waits 5s for the caller to start after the greeting; later turns are snappy.
  local silence = (turn == 1) and FIRST_SILENCE_SECS or SILENCE_SECS
  session:recordFile(inpath, MAX_RECORD_SECS, SILENCE_THRESHOLD, silence)

  if not session:ready() then break end

  -- Trigger the backend to process the recording and write the reply WAV,
  -- passing the session id and caller number for memory + caller-id lookup.
  local url = string.format(
    "%s?infile=%s&replyfile=%s&session_id=%s&caller=%s",
    BACKEND, infile, replyfile, urlencode(session_id), urlencode(caller)
  )
  freeswitch.consoleLog("INFO", "voxturn IVR turn " .. turn .. " -> " .. url .. "\n")
  -- Fire the backend call in the BACKGROUND so processing overlaps the filler
  -- prompt instead of leaving the caller in silence. busybox wget has no `-T`
  -- (it SEGFAULTS on it), so the cap comes from the external `timeout` command.
  os.execute(string.format("timeout 90 wget -q -O - '%s' >/dev/null 2>&1 &", url))

  -- Play a (randomly chosen) short "please wait" line while the backend works.
  session:streamFile(FILLERS[math.random(#FILLERS)])

  -- Then wait for the reply WAV to appear (poll up to ~25s).
  local reply = nil
  for _ = 1, 50 do
    if not session:ready() then break end
    local f = io.open(replypath, "r")
    if f then f:close(); reply = true; break end
    session:sleep(500)
  end

  if reply then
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
