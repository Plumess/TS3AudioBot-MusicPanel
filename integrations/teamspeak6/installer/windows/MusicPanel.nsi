# -*- coding: utf-8 -*-
Target amd64-unicode
RequestExecutionLevel user
Name "MusicPanel"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\MusicPanel"
SetCompressor /SOLID lzma

!include "MUI2.nsh"
!include "x64.nsh"
!include "WinMessages.nsh"

!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MusicPanelTS6"
!define MUI_ABORTWARNING
!define MUI_ICON "${ART}\musicpanel.ico"
!define MUI_UNICON "${ART}\musicpanel.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${ART}\welcome.bmp"
!define MUI_WELCOMEPAGE_TITLE "安装 MusicPanel"
!define MUI_WELCOMEPAGE_TEXT "MusicPanel 将安装到当前用户，不会修改 TeamSpeak。"
!define MUI_PAGE_CUSTOMFUNCTION_SHOW WelcomeButton
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchMusicPanel
!define MUI_FINISHPAGE_RUN_TEXT "启动 MusicPanel"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=2052 "ProductName" "MusicPanel"
VIAddVersionKey /LANG=2052 "FileDescription" "MusicPanel TS6 Setup"
VIAddVersionKey /LANG=2052 "CompanyName" "MusicPanel"
VIAddVersionKey /LANG=2052 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=2052 "LegalCopyright" "MusicPanel contributors"

Function WelcomeButton
  GetDlgItem $0 $HWNDPARENT 1
  SendMessage $0 ${WM_SETTEXT} 0 "STR:安装"
FunctionEnd

Function LaunchMusicPanel
  Exec '"$INSTDIR\runtime\bin\pythonw.exe" -B -E -s "$INSTDIR\app\launch.pyw"'
FunctionEnd

Function .onInit
  SetShellVarContext current
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "MusicPanel 需要 64 位 Windows。"
    Abort
  ${EndIf}
  System::Call 'kernel32::OpenMutexW(i 0x00100000, i 0, w "Local\MusicPanelTS6Application") p .r0'
  ${If} $0 != 0
    System::Call 'kernel32::CloseHandle(p r0)'
    MessageBox MB_ICONEXCLAMATION "请退出 MusicPanel 后再安装。"
    Abort
  ${EndIf}
FunctionEnd

Section "MusicPanel"
  RMDir /r "$INSTDIR\app"
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\MusicPanel"
  CreateShortcut "$SMPROGRAMS\MusicPanel\MusicPanel.lnk" "$INSTDIR\runtime\bin\pythonw.exe" '-B -E -s "$INSTDIR\app\launch.pyw"' "$INSTDIR\app\musicpanel.ico"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "MusicPanel"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "MusicPanel"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Function un.onInit
  SetShellVarContext current
  System::Call 'kernel32::OpenMutexW(i 0x00100000, i 0, w "Local\MusicPanelTS6Application") p .r0'
  ${If} $0 != 0
    System::Call 'kernel32::CloseHandle(p r0)'
    MessageBox MB_ICONEXCLAMATION "请退出 MusicPanel 后再卸载。"
    Abort
  ${EndIf}
FunctionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\MusicPanel\MusicPanel.lnk"
  RMDir "$SMPROGRAMS\MusicPanel"
  Delete "$LOCALAPPDATA\MusicPanel\connection.dat"
  Delete "$LOCALAPPDATA\MusicPanel\connection.tmp"
  Delete "$LOCALAPPDATA\MusicPanel\remote-app.dat"
  Delete "$LOCALAPPDATA\MusicPanel\remote-app.tmp"
  Delete "$LOCALAPPDATA\MusicPanel\loaders.cache"
  Delete "$LOCALAPPDATA\MusicPanel\startup.log"
  Delete "$LOCALAPPDATA\MusicPanel\appearance"
  Delete "$LOCALAPPDATA\MusicPanel\player-window.json"
  Delete "$LOCALAPPDATA\MusicPanel\player-window.tmp"
  RMDir "$LOCALAPPDATA\MusicPanel"
  Delete "$INSTDIR\Third-party.txt"
  Delete "$INSTDIR\License.txt"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
