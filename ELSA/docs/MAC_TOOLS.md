# ELSA Advanced macOS Tools

v24 adds a broader macOS control layer without changing the stable typed-chat or voice-output path.

## Apps

- Open an app
- Activate / bring to front
- Hide
- Quit
- List visible running apps

## Audio

- Get volume
- Set volume (0-100)
- Mute / unmute

## Display

- Put display to sleep
- Brightness get/set when the optional `brightness` command is installed

Brightness is intentionally optional because macOS does not expose a simple stable built-in CLI for all Macs.

## Clipboard

- Read current text clipboard
- Copy text to clipboard
- Clear clipboard

ELSA only reads clipboard when you explicitly ask.

## Screenshots

- Full screen
- Interactive selection
- Window selection

Default output goes to Desktop with an ELSA timestamped filename.

## File actions

- Open
- Reveal in Finder
- Copy path
- Copy
- Move
- Rename
- Duplicate
- Compress to ZIP
- Extract ZIP
- Move to Trash

Safety:
- file actions are restricted to your Home directory
- existing destinations are not overwritten unless explicitly requested
- Trash requires explicit confirmation
- permanent delete is not exposed

## Media

Controls Music or Spotify:
- play / pause / toggle
- next / previous
- current track status

## System info

- Battery
- Disk usage
- CPU / memory
- Local network / IP

## Power

- Lock Mac
- Display sleep
- Full Mac sleep (confirmation required)
- Shutdown / restart (confirmation required)

ELSA's own `exit` / sleep command is separate from shutting down macOS.
