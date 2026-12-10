; Chaco Worker installer hooks.
;
; The Worker listens on TCP 7100 so the main system can reach it.  Windows
; blocks that inbound port by default, so the installer creates the firewall
; rule itself — no manual netsh step for the user.

!macro NSIS_HOOK_POSTINSTALL
  DetailPrint "Adding firewall rule for Chaco Worker (TCP 7100)..."
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="Chaco Worker"'
  nsExec::ExecToLog 'netsh advfirewall firewall add rule name="Chaco Worker" dir=in action=allow protocol=TCP localport=7100 profile=any enable=yes'
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  DetailPrint "Removing Chaco Worker firewall rule..."
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="Chaco Worker"'
!macroend
