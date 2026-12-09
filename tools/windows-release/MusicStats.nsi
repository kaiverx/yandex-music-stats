Unicode true
Name "MusicStats"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\MusicStats"
RequestExecutionLevel user
SetCompressor /SOLID lzma
ShowInstDetails nevershow

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\app\MusicStats.exe"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"

Var NoShortcuts

Function CheckRunning
    System::Call 'kernel32::OpenMutexW(i 0x00100000, i 0, w "Local\MusicStatsDesktop-18081") p .r0'
    ${If} $0 != 0
        System::Call 'kernel32::CloseHandle(p r0)'
        MessageBox MB_OK|MB_ICONEXCLAMATION "Закройте MusicStats через меню значка возле часов и повторите установку." /SD IDOK
        Abort
    ${EndIf}
FunctionEnd

Function .onInit
    ${GetParameters} $0
    ${GetOptions} $0 "/NO_SHORTCUTS" $1
    ${IfNot} ${Errors}
        StrCpy $NoShortcuts 1
    ${EndIf}
    Call CheckRunning
FunctionEnd

Section
    SetOutPath "$INSTDIR\app"
    SetOverwrite on
    File /r "${STAGE}\*"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    ${If} $NoShortcuts != 1
        CreateShortcut "$SMPROGRAMS\MusicStats.lnk" "$INSTDIR\app\MusicStats.exe"
        WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MusicStats" "DisplayName" "MusicStats"
        WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MusicStats" "DisplayVersion" "0.1.0"
        WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MusicStats" "UninstallString" '"$INSTDIR\Uninstall.exe"'
        WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MusicStats" "DisplayIcon" "$INSTDIR\app\MusicStats.exe"
    ${EndIf}
SectionEnd

Section "Uninstall"
    System::Call 'kernel32::OpenMutexW(i 0x00100000, i 0, w "Local\MusicStatsDesktop-18081") p .r0'
    ${If} $0 != 0
        System::Call 'kernel32::CloseHandle(p r0)'
        MessageBox MB_OK|MB_ICONEXCLAMATION "Сначала закройте MusicStats через меню значка возле часов." /SD IDOK
        Abort
    ${EndIf}
    RMDir /r "$INSTDIR\app"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
    Delete "$SMPROGRAMS\MusicStats.lnk"
    DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MusicStats"
SectionEnd
