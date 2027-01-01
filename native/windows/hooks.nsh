; Kill UI + backend before install/uninstall (backend locks resources/*.exe).
!macro KillResoniteMcpFleetProcesses
  DetailPrint "Stopping resonite-mcp processes..."
  ExecWait 'taskkill /F /IM resonite-mcp-backend.exe /T' $0
  ExecWait 'taskkill /F /IM resonite-mcp-native.exe /T' $0
  !if "${INSTALLMODE}" == "currentUser"
    nsis_tauri_utils::KillProcessCurrentUser "resonite-mcp-backend.exe"
    Pop $0
    nsis_tauri_utils::KillProcessCurrentUser "resonite-mcp-native.exe"
    Pop $0
  !else
    nsis_tauri_utils::KillProcess "resonite-mcp-backend.exe"
    Pop $0
    nsis_tauri_utils::KillProcess "resonite-mcp-native.exe"
    Pop $0
  !endif
  Sleep 2000
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro KillResoniteMcpFleetProcesses
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro KillResoniteMcpFleetProcesses
!macroend
