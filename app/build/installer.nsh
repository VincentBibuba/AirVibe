; AirVibe's own parts of the Windows installer, included by electron-builder's NSIS
; template (app/package.json build.nsis.include): the Options page (data folder, shortcuts, start with Windows), the
; flags of the silent install, and the uninstaller's questions. UTF-8 (electron-builder runs makensis with
; -INPUTCHARSET UTF8 and -WX, so a warning fails the build). Language ids: 1033 en, 2052 zh-CN, 1028 zh-TW, 1041 ja.
;
; Silent:  AirVibe-Setup-<v>.exe /S [/DATADIR=<folder>] [/NODESKTOP] [/NOSTARTMENU] [/AUTOSTART] [/RUN]
;          [/SETUP [/LANGS=zh,en] [/ENGINE=auto] [/KEYS=auto] [/AGENT=auto] [/WORKDIR=<project folder>] [/CHINA]
;          [/NOMODEL]] [/D=<install folder>]
;          Exit code 2: /DATADIR or /D is not a full folder path ("D:\AirVibe"; never a drive's root, "D:" or "D:x").
;          A /DATADIR that already holds other files gets an AirVibe folder inside it (HKCU\Software\AirVibe DataDir).
;          /DATADIR and /WORKDIR take a path with spaces as /DATADIR="D:\My Data" or "/DATADIR=D:\My Data".
; Uninstall silently: "Uninstall AirVibe.exe" /S [/DELETEDATA]

!include nsDialogs.nsh
!include LogicLib.nsh
!include FileFunc.nsh

!define KV_NAME "AirVibe"
!define KV_REG "Software\AirVibe"
!define KV_RUN "Software\Microsoft\Windows\CurrentVersion\Run"
!define KV_RUN_APPROVED "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
; the uninstaller deletes data only from a folder with this file in it (written here, never by hand), and there only
; what AirVibe makes (kvDeleteOwn): the user's own files in that folder stay
!define KV_MARK "airvibe-data.txt"

; $R9 = 1 when PATH is a full folder path: "X:\folder" or "\\server\share...", never a drive's root ("X:\", "X:"), a
; relative path or "X:folder" (relative to that drive's current folder)
!macro kvValidDir PATH
  Push $R8
  StrCpy $R9 0
  StrLen $R8 "${PATH}"
  ${If} $R8 > 3
    StrCpy $R8 "${PATH}" 2 1
    ${If} $R8 == ":\"
    ${OrIf} $R8 == ":/"
      StrCpy $R9 1
    ${EndIf}
    StrCpy $R8 "${PATH}" 2
    ${If} $R8 == "\\"
      StrCpy $R9 1
    ${EndIf}
  ${EndIf}
  Pop $R8
!macroend

; $R9 = the data folder in the app's pointer (%APPDATA%\AirVibe\data-dir, UTF-16 with a byte order mark, written by
; kvWritePointer), "" when there is none
!macro kvReadPointer
  Push $R8
  Push $R7
  StrCpy $R9 ""
  ClearErrors
  FileOpen $R8 "$APPDATA\${KV_NAME}\data-dir" r
  ${IfNot} ${Errors}
    FileReadWord $R8 $R7
    ${If} $R7 == 65279
      FileReadUTF16LE $R8 $R9
    ${EndIf}
    FileClose $R8
  ${EndIf}
  ${DoWhile} $R9 != ""
    StrCpy $R7 $R9 1 -1
    ${If} $R7 != "$\r"
    ${AndIf} $R7 != "$\n"
      ${ExitDo}
    ${EndIf}
    StrCpy $R9 $R9 -1
  ${Loop}
  Pop $R7
  Pop $R8
!macroend

; VAR without a trailing slash ("D:\Data\" -> "D:\Data")
!macro kvTrimSlash VAR
  StrCpy $R9 ${VAR} 1 -1
  ${If} $R9 == "\"
  ${OrIf} $R9 == "/"
    StrCpy ${VAR} ${VAR} -1
  ${EndIf}
!macroend

Var kvDataDir
!ifdef BUILD_UNINSTALLER
Var kvDeleteData
!else
Var kvDesktop
Var kvStartMenu
Var kvAutostart
Var kvSetup
Var kvSetupArgs
Var kvRun
Var kvSuggested
Var kvBestDrive
Var kvBestFree
Var kvSystemDrive
Var kvDlg
Var kvDataField
Var kvSpaceLabel
Var kvDesktopBox
Var kvStartMenuBox
Var kvAutostartBox
Var kvU
Var kvFind
Var kvName
Var kvSeen
Var kvForeign
!endif

!macro customHeader
  ; each language's own UI font (NSIS's default, MS Shell Dlg, is SimSun / MS UI Gothic on a Chinese or Japanese Windows)
  SetFont /LANG=1033 "Segoe UI" 9
  SetFont /LANG=2052 "Microsoft YaHei UI" 9
  SetFont /LANG=1028 "Microsoft JhengHei UI" 9
  SetFont /LANG=1041 "Yu Gothic UI" 9
  LangString kvOptTitle 1033 "Options"
  LangString kvOptTitle 2052 "选项"
  LangString kvOptTitle 1028 "選項"
  LangString kvOptTitle 1041 "オプション"
  LangString kvOptSub 1033 "Where the speech models go, and how AirVibe starts."
  LangString kvOptSub 2052 "语音模型放在哪里，以及 AirVibe 怎么启动。"
  LangString kvOptSub 1028 "語音模型放在哪裡，以及 AirVibe 如何啟動。"
  LangString kvOptSub 1041 "音声モデルの保存先と、AirVibe の起動方法を選びます。"
  LangString kvDataLabel 1033 "Data folder (speech models, Python, settings)"
  LangString kvDataLabel 2052 "数据文件夹（语音模型、Python、设置）"
  LangString kvDataLabel 1028 "資料夾（語音模型、Python、設定）"
  LangString kvDataLabel 1041 "データフォルダー（音声モデル、Python、設定）"
  LangString kvBrowse 1033 "Browse..."
  LangString kvBrowse 2052 "浏览..."
  LangString kvBrowse 1028 "瀏覽..."
  LangString kvBrowse 1041 "参照..."
  LangString kvFree1 1033 "Free on this drive: "
  LangString kvFree1 2052 "该磁盘剩余："
  LangString kvFree1 1028 "此磁碟剩餘："
  LangString kvFree1 1041 "このドライブの空き: "
  LangString kvFree2 1033 " GB. The speech model and Python need 0.7 to 12 GB, depending on your PC."
  LangString kvFree2 2052 " GB。语音模型和 Python 需要 0.7 到 12 GB（取决于电脑配置）。"
  LangString kvFree2 1028 " GB。語音模型和 Python 需要 0.7 到 12 GB（取決於電腦配置）。"
  LangString kvFree2 1041 " GB。音声モデルと Python に 0.7〜12 GB 必要です（PC により異なります）。"
  LangString kvSuggestedText 1033 "The system drive is nearly full, so another drive is suggested."
  LangString kvSuggestedText 2052 "系统盘空间不多，所以建议放到其他磁盘。"
  LangString kvSuggestedText 1028 "系統磁碟空間不多，所以建議放到其他磁碟。"
  LangString kvSuggestedText 1041 "システムドライブの空きが少ないため、別のドライブをおすすめしています。"
  LangString kvDesktopText 1033 "Create a desktop shortcut"
  LangString kvDesktopText 2052 "创建桌面快捷方式"
  LangString kvDesktopText 1028 "建立桌面捷徑"
  LangString kvDesktopText 1041 "デスクトップにショートカットを作成"
  LangString kvStartMenuText 1033 "Create a Start-menu shortcut"
  LangString kvStartMenuText 2052 "创建开始菜单快捷方式"
  LangString kvStartMenuText 1028 "建立開始功能表捷徑"
  LangString kvStartMenuText 1041 "スタートメニューにショートカットを作成"
  LangString kvAutostartText 1033 "Start AirVibe when Windows starts"
  LangString kvAutostartText 2052 "Windows 启动时自动启动 AirVibe"
  LangString kvAutostartText 1028 "Windows 啟動時自動啟動 AirVibe"
  LangString kvAutostartText 1041 "Windows の起動時に AirVibe を起動"
  LangString kvBadDir 1033 "Choose a folder, not a whole drive (for example D:\AirVibe)."
  LangString kvBadDir 2052 "请选择一个文件夹，而不是整个磁盘（例如 D:\AirVibe）。"
  LangString kvBadDir 1028 "請選擇一個資料夾，而不是整個磁碟（例如 D:\AirVibe）。"
  LangString kvBadDir 1041 "ドライブ全体ではなくフォルダーを選んでください（例: D:\AirVibe）。"
  LangString kvAskDelete 1033 "Also delete your AirVibe data: speech models, Python, settings and learned words?$\r$\n$\r$\nChoose No to keep them for a later install."
  LangString kvAskDelete 2052 "同时删除 AirVibe 的数据吗？包括语音模型、Python、设置和学到的词。$\r$\n$\r$\n选「否」会保留，以后重新安装时可以直接用。"
  LangString kvAskDelete 1028 "同時刪除 AirVibe 的資料嗎？包括語音模型、Python、設定和學到的詞。$\r$\n$\r$\n選「否」會保留，以後重新安裝時可以直接使用。"
  LangString kvAskDelete 1041 "AirVibe のデータ（音声モデル、Python、設定、覚えた単語）も削除しますか？$\r$\n$\r$\n「いいえ」を選ぶと残し、再インストール時にそのまま使えます。"
  LangString kvKeptOther 1033 "AirVibe's data is deleted. Files AirVibe did not make are still in this folder:"
  LangString kvKeptOther 2052 "AirVibe 的数据已删除。这个文件夹里还有不是 AirVibe 建的文件，已保留："
  LangString kvKeptOther 1028 "AirVibe 的資料已刪除。這個資料夾裡還有不是 AirVibe 建立的檔案，已保留："
  LangString kvNoRoom 1033 "This folder and the AirVibe and AirVibe-data folders inside it already hold other files. Choose an empty or new folder for AirVibe's data:"
  LangString kvNoRoom 2052 "这个文件夹和里面的 AirVibe、AirVibe-data 文件夹都已经有别的文件了。请给 AirVibe 的数据选一个空的或新的文件夹："
  LangString kvNoRoom 1028 "這個資料夾和裡面的 AirVibe、AirVibe-data 資料夾都已經有別的檔案了。請為 AirVibe 的資料選一個空的或新的資料夾："
  LangString kvNoRoom 1041 "このフォルダーと中の AirVibe、AirVibe-data フォルダーには、すでにほかのファイルがあります。AirVibe のデータ用に空のフォルダーか新しいフォルダーを選んでください:"
  LangString kvKeptOther 1041 "AirVibe のデータを削除しました。AirVibe が作成していないファイルはこのフォルダーに残しています:"

!ifndef BUILD_UNINSTALLER
  ; the free GB of a folder's drive (its first three letters, "D:\"); 0 when it cannot be read
  Function kvFreeGb
    Exch $R0
    Push $R1
    StrCpy $R1 $R0 3
    ClearErrors
    ${DriveSpace} $R1 "/D=F /S=G" $R0
    ${If} ${Errors}
      StrCpy $R0 0
    ${EndIf}
    Pop $R1
    Exch $R0
  FunctionEnd

  ; GetDrives' callback: the fixed drive with the most free space, the system drive left out
  Function kvDriveFound
    ${If} $9 != $kvSystemDrive
      ClearErrors
      ${DriveSpace} $9 "/D=F /S=G" $R5
      ${IfNot} ${Errors}
      ${AndIf} $R5 > $kvBestFree
        StrCpy $kvBestFree $R5
        StrCpy $kvBestDrive $9
      ${EndIf}
    ${EndIf}
    Push $0
  FunctionEnd

  ; the default data folder, or another drive when the system drive has less than 10 GB free and one has 20 or more
  Function kvSuggestDataDir
    StrCpy $kvDataDir "$LOCALAPPDATA\${KV_NAME}"
    StrCpy $kvSuggested 0
    StrCpy $kvSystemDrive $WINDIR 3
    Push $kvSystemDrive
    Call kvFreeGb
    Pop $R4
    ${If} $R4 < 10
      StrCpy $kvBestFree 0
      StrCpy $kvBestDrive ""
      ${GetDrives} "HDD" kvDriveFound
      ${If} $kvBestFree >= 20
        StrCpy $kvDataDir "$kvBestDrive${KV_NAME}"
        StrCpy $kvSuggested 1
      ${EndIf}
    ${EndIf}
  FunctionEnd

  Function kvUpdateSpace
    Push $kvDataDir
    Call kvFreeGb
    Pop $R0
    StrCpy $R1 "$(kvFree1)$R0$(kvFree2)"
    ${If} $kvSuggested == 1
      StrCpy $R1 "$R1$\r$\n$(kvSuggestedText)"
    ${EndIf}
    ${NSD_SetText} $kvSpaceLabel $R1
  FunctionEnd

  Function kvBrowseClick
    ${NSD_GetText} $kvDataField $R0
    nsDialogs::SelectFolderDialog "$(kvDataLabel)" $R0
    Pop $R0
    ${If} $R0 != error
    ${AndIf} $R0 != ""
      ; a folder of its own inside the one picked, unless it is one already
      ${GetFileName} $R0 $R1
      ${If} $R1 != "${KV_NAME}"
        StrCpy $R2 $R0 1 -1
        ${If} $R2 == "\"
          StrCpy $R0 "$R0${KV_NAME}"
        ${Else}
          StrCpy $R0 "$R0\${KV_NAME}"
        ${EndIf}
      ${EndIf}
      ${NSD_SetText} $kvDataField $R0
      StrCpy $kvDataDir $R0
      StrCpy $kvSuggested 0
      Call kvUpdateSpace
    ${EndIf}
  FunctionEnd

  Function kvOptionsShow
    ${If} ${isUpdated}
      Abort
    ${EndIf}
    !insertmacro MUI_HEADER_TEXT "$(kvOptTitle)" "$(kvOptSub)"
    nsDialogs::Create 1018
    Pop $kvDlg
    ${If} $kvDlg == error
      Abort
    ${EndIf}
    ${NSD_CreateLabel} 0 0 100% 10u "$(kvDataLabel)"
    Pop $R0
    ${NSD_CreateText} 0 12u 76% 13u "$kvDataDir"
    Pop $kvDataField
    ${NSD_CreateButton} 78% 11u 22% 15u "$(kvBrowse)"
    Pop $R0
    ${NSD_OnClick} $R0 kvBrowseClick
    ${NSD_CreateLabel} 0 30u 100% 22u ""
    Pop $kvSpaceLabel
    Call kvUpdateSpace
    ${NSD_CreateCheckbox} 0 62u 100% 12u "$(kvDesktopText)"
    Pop $kvDesktopBox
    ${If} $kvDesktop == 1
      ${NSD_Check} $kvDesktopBox
    ${EndIf}
    ${NSD_CreateCheckbox} 0 78u 100% 12u "$(kvStartMenuText)"
    Pop $kvStartMenuBox
    ${If} $kvStartMenu == 1
      ${NSD_Check} $kvStartMenuBox
    ${EndIf}
    ${NSD_CreateCheckbox} 0 94u 100% 12u "$(kvAutostartText)"
    Pop $kvAutostartBox
    ${If} $kvAutostart == 1
      ${NSD_Check} $kvAutostartBox
    ${EndIf}
    nsDialogs::Show
  FunctionEnd

  Function kvOptionsLeave
    ${NSD_GetText} $kvDataField $R0
    !insertmacro kvTrimSlash $R0
    !insertmacro kvValidDir $R0
    ${If} $R9 == 0
      MessageBox MB_OK|MB_ICONEXCLAMATION "$(kvBadDir)"
      Abort
    ${EndIf}
    StrCpy $kvDataDir $R0
    Call kvOwnDataDir
    ${If} $R9 == 0
      MessageBox MB_OK|MB_ICONEXCLAMATION "$(kvNoRoom)$\r$\n$\r$\n$kvDataDir"
      Abort
    ${EndIf}
    ${NSD_GetState} $kvDesktopBox $kvDesktop
    ${NSD_GetState} $kvStartMenuBox $kvStartMenu
    ${NSD_GetState} $kvAutostartBox $kvAutostart
  FunctionEnd

  ; $R9 = 1 when the folder $kvU may hold AirVibe's data: it is not there or empty, it carries the marker
  ; (airvibe-data.txt, written only by AirVibe), or it is an older source install's: config.toml starting with
  ; "# AirVibe settings" and nothing but AirVibe's own names next to it. A config.toml, settings.json or runtime
  ; folder alone proves nothing: a project folder of the user's can hold them too
  Function kvUsable
    StrCpy $R9 1
    ${If} ${FileExists} "$kvU\${KV_MARK}"
      Return
    ${EndIf}
    StrCpy $kvSeen 0
    StrCpy $kvForeign 0
    ClearErrors
    FindFirst $kvFind $kvName "$kvU\*.*"
    ${DoUntil} ${Errors}
      ${If} $kvName != "."
      ${AndIf} $kvName != ".."
        StrCpy $kvSeen 1
        StrCpy $R8 $kvName 5
        StrCpy $R7 $kvName 4 -4
        StrCpy $R6 $kvName 6 -6
        ${If} $kvName == "runtime"
        ${OrIf} $kvName == "python"
        ${OrIf} $kvName == "cache"
        ${OrIf} $kvName == "models"
        ${OrIf} $kvName == "undo"
        ${OrIf} $kvName == "vibe_audio"
        ${OrIf} $kvName == "sessions"
        ${OrIf} $kvName == "modes"
        ${OrIf} $kvName == "config.toml"
        ${OrIf} $kvName == "settings.json"
        ${OrIf} $kvName == "vibe.json"
        ${OrIf} $kvName == "vocabulary.json"
        ${OrIf} $kvName == "overlay.json"
        ${OrIf} $kvName == "api-token"
        ${OrIf} $kvName == "engine-path"
        ${OrIf} $kvName == "engine-advice-shown"
        ${OrIf} $kvName == "install-result.json"
        ${OrIf} $kvName == "dictation_log.jsonl"
        ${OrIf} $kvName == ".write-test"
        ${OrIf} $R8 == "vibe_"
        ${OrIf} $R7 == ".log"
        ${OrIf} $R6 == ".log.1"
        ${Else}
          StrCpy $kvForeign 1
        ${EndIf}
      ${EndIf}
      FindNext $kvFind $kvName
    ${Loop}
    FindClose $kvFind
    ${If} $kvSeen == 0
      Return
    ${EndIf}
    StrCpy $R9 0
    ${If} $kvForeign == 0
    ${AndIf} ${FileExists} "$kvU\config.toml"
      ClearErrors
      FileOpen $R7 "$kvU\config.toml" r
      ${IfNot} ${Errors}
        FileRead $R7 $R8
        FileClose $R7
        StrCpy $R8 $R8 20
        ${If} $R8 S== "# AirVibe settings"
          StrCpy $R9 1
        ${EndIf}
      ${EndIf}
    ${EndIf}
  FunctionEnd

  ; the data folder AirVibe may use for $kvDataDir: that folder, else an AirVibe folder inside it, else
  ; AirVibe-data inside it (kvUsable for each); $R9 = 0 when none of the three may be used
  Function kvOwnDataDir
    StrCpy $kvU $kvDataDir
    Call kvUsable
    ${If} $R9 == 1
      Return
    ${EndIf}
    StrCpy $kvU "$kvDataDir\${KV_NAME}"
    Call kvUsable
    ${If} $R9 == 0
      StrCpy $kvU "$kvDataDir\${KV_NAME}-data"
      Call kvUsable
    ${EndIf}
    ${If} $R9 == 1
      DetailPrint "The data folder holds other files: AirVibe's data goes to $kvU"
      StrCpy $kvDataDir $kvU
    ${EndIf}
  FunctionEnd

  ; the data folder pointer: UTF-16 with a byte order mark (the app's runtime.js and airvibe.config read it)
  Function kvWritePointer
    CreateDirectory "$APPDATA\${KV_NAME}"
    ClearErrors
    FileOpen $R0 "$APPDATA\${KV_NAME}\data-dir" w
    ${IfNot} ${Errors}
      FileWriteWord $R0 0xFEFF
      FileWriteUTF16LE $R0 "$kvDataDir$\r$\n"
      FileClose $R0
    ${EndIf}
  FunctionEnd

!endif
!macroend

; "/NAME=value" from the command line into $R1 ("" when absent)
!macro kvOption NAME
  ClearErrors
  ${GetOptions} $R0 "/${NAME}=" $R1
  ${If} ${Errors}
    StrCpy $R1 ""
  ${EndIf}
!macroend

; "/NAME=value" with the quotes around the whole flag (as PowerShell's Start-Process and agents often write it) into
; /NAME="value" in $R0: GetOptions skips everything between quotes, so the flag was silently ignored and the default
; folder used (cn-laptop test, 2026-12-11)
!macro kvUnquoteFlag NAME
  Push $R3
  Push $R4
  Push $R5
  Push $R6
  Push $R7
  StrCpy $R3 `"/${NAME}=`
  StrLen $R4 $R3
  StrCpy $R5 0
  ${Do}
    StrCpy $R6 $R0 $R4 $R5
    ${If} $R6 == ""
      ${Break}
    ${EndIf}
    ${If} $R6 == $R3  ; case-insensitive, as GetOptions is
      StrCpy $R6 $R0 $R5
      IntOp $R7 $R5 + $R4
      StrCpy $R7 $R0 "" $R7
      StrCpy $R0 `$R6/${NAME}="$R7`
    ${EndIf}
    IntOp $R5 $R5 + 1
  ${Loop}
  Pop $R7
  Pop $R6
  Pop $R5
  Pop $R4
  Pop $R3
!macroend

; a folder flag that is not a full folder path: said in a window unless silent, exit code 2
!macro kvRefuse WHAT
  ${IfNot} ${Silent}
    MessageBox MB_OK|MB_ICONEXCLAMATION "$(kvBadDir)$\r$\n$\r$\n${WHAT}"
  ${EndIf}
  SetErrorLevel 2
  Quit
!macroend

!macro customInit
  ; the last install's choices (the data folder also from the app's pointer, which outlives an uninstall that kept the
  ; data), else the defaults; then the command line's flags
  ReadRegStr $kvDataDir HKCU "${KV_REG}" "DataDir"
  ${If} $kvDataDir == ""
    !insertmacro kvReadPointer
    StrCpy $kvDataDir $R9
  ${EndIf}
  StrCpy $kvSuggested 0
  !insertmacro kvValidDir $kvDataDir
  ${If} $R9 == 0
    Call kvSuggestDataDir
  ${EndIf}
  ReadRegStr $kvDesktop HKCU "${KV_REG}" "Desktop"
  ${If} $kvDesktop == ""
    StrCpy $kvDesktop 1
  ${EndIf}
  ReadRegStr $kvStartMenu HKCU "${KV_REG}" "StartMenu"
  ${If} $kvStartMenu == ""
    StrCpy $kvStartMenu 1
  ${EndIf}
  ReadRegStr $kvAutostart HKCU "${KV_REG}" "Autostart"
  ${If} $kvAutostart == ""
    StrCpy $kvAutostart 0
  ${EndIf}
  StrCpy $kvSetup 0
  StrCpy $kvRun 0
  StrCpy $kvSetupArgs ""
  ${GetParameters} $R0
  !insertmacro kvUnquoteFlag "DATADIR"
  !insertmacro kvUnquoteFlag "WORKDIR"
  ; /LANG=1033|2052|1028|1041: the installer's language instead of the system's (screenshots, support)
  !insertmacro kvOption "LANG"
  ${If} $R1 != ""
    StrCpy $LANGUAGE $R1
  ${EndIf}
  !insertmacro kvOption "DATADIR"
  ${If} $R1 != ""
    !insertmacro kvTrimSlash $R1
    !insertmacro kvValidDir $R1
    ${If} $R9 == 0
      !insertmacro kvRefuse "/DATADIR=$R1"
    ${EndIf}
    StrCpy $kvDataDir $R1
  ${EndIf}
  ; /D= too: "D:x" would install into a folder relative to that drive's current one
  !insertmacro kvValidDir $INSTDIR
  ${If} $R9 == 0
    !insertmacro kvRefuse "/D=$INSTDIR"
  ${EndIf}
  ; the data folder, its AirVibe folder or its AirVibe-data folder: never one that holds the user's own files
  Call kvOwnDataDir
  ${If} $R9 == 0
  ${AndIf} ${Silent}
    SetErrorLevel 2
    Quit
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/NODESKTOP" $R1
  ${IfNot} ${Errors}
    StrCpy $kvDesktop 0
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/NOSTARTMENU" $R1
  ${IfNot} ${Errors}
    StrCpy $kvStartMenu 0
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/AUTOSTART" $R1
  ${IfNot} ${Errors}
    StrCpy $kvAutostart 1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/RUN" $R1
  ${IfNot} ${Errors}
    StrCpy $kvRun 1
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/SETUP" $R1
  ${IfNot} ${Errors}
    StrCpy $kvSetup 1
  ${EndIf}
  !insertmacro kvOption "LANGS"
  ${If} $R1 != ""
    StrCpy $kvSetupArgs "$kvSetupArgs --languages=$R1"
  ${EndIf}
  !insertmacro kvOption "ENGINE"
  ${If} $R1 != ""
    StrCpy $kvSetupArgs "$kvSetupArgs --engine=$R1"
  ${EndIf}
  !insertmacro kvOption "KEYS"
  ${If} $R1 != ""
    StrCpy $kvSetupArgs "$kvSetupArgs --keys=$R1"
  ${EndIf}
  !insertmacro kvOption "AGENT"
  ${If} $R1 != ""
    StrCpy $kvSetupArgs "$kvSetupArgs --agent=$R1"
  ${EndIf}
  ; the agent's project folder (default: Documents\AirVibe, which the engine makes on first use)
  !insertmacro kvOption "WORKDIR"
  ${If} $R1 != ""
    StrCpy $kvSetupArgs '$kvSetupArgs "--workdir=$R1"'
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/CHINA" $R1
  ${IfNot} ${Errors}
    StrCpy $kvSetupArgs "$kvSetupArgs --china"
  ${EndIf}
  ClearErrors
  ${GetOptions} $R0 "/NOMODEL" $R1
  ${IfNot} ${Errors}
    StrCpy $kvSetupArgs "$kvSetupArgs --no-model"
  ${EndIf}
!macroend

; the welcome page with the sidebar picture (electron-builder's assisted installer starts at the folder page)
!macro customWelcomePage
  !insertmacro MUI_PAGE_WELCOME
!macroend

; per user, always: no "for all users" page and no administrator prompt (the engine and its models are per user)
!macro customInstallMode
  StrCpy $isForceCurrentInstall "1"
!macroend

!macro customPageAfterChangeDir
  Page custom kvOptionsShow kvOptionsLeave
!macroend

!macro customInstall
  ; the data folder (chosen by kvOwnDataDir: never a folder of the user's own files), marked as AirVibe's at once, and
  ; where the app finds it when it is not the default
  CreateDirectory "$kvDataDir"
  ClearErrors
  FileOpen $R0 "$kvDataDir\${KV_MARK}" w
  ${IfNot} ${Errors}
    FileWrite $R0 "AirVibe data folder. Uninstalling AirVibe may delete what AirVibe made in it (it asks first).$\r$\n"
    FileClose $R0
  ${EndIf}
  ; only this user and SYSTEM may open it (the API token, the dictation log): outside the user profile (D:\AirVibe)
  ; it would otherwise inherit "Authenticated Users: modify" from the drive
  ReadEnvStr $R1 USERDOMAIN
  ReadEnvStr $R2 USERNAME
  nsExec::Exec 'icacls "$kvDataDir" /inheritance:r /grant:r "$R1\$R2:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" /Q'
  Pop $R0
  ${If} $kvDataDir == "$LOCALAPPDATA\${KV_NAME}"
    Delete "$APPDATA\${KV_NAME}\data-dir"
  ${Else}
    Call kvWritePointer
  ${EndIf}
  WriteRegStr HKCU "${KV_REG}" "DataDir" "$kvDataDir"
  WriteRegStr HKCU "${KV_REG}" "Desktop" "$kvDesktop"
  WriteRegStr HKCU "${KV_REG}" "StartMenu" "$kvStartMenu"
  ; shortcuts not wanted (electron-builder made both)
  ${If} $kvDesktop == 0
    WinShell::UninstShortcut "$newDesktopLink"
    Delete "$newDesktopLink"
  ${EndIf}
  ${If} $kvStartMenu == 0
    WinShell::UninstShortcut "$newStartMenuLink"
    Delete "$newStartMenuLink"
    StrCpy $launchLink "$appExe"
  ${EndIf}
  ; start with Windows: the app's own login item (HKCU Run "AirVibe", as its tray checkbox writes it); an update
  ; keeps whatever the tray set since
  ${IfNot} ${isUpdated}
    WriteRegStr HKCU "${KV_REG}" "Autostart" "$kvAutostart"
    ${If} $kvAutostart == 1
      WriteRegStr HKCU "${KV_RUN}" "${KV_NAME}" '"$appExe" "--airvibe-data=$kvDataDir"'
    ${Else}
      DeleteRegValue HKCU "${KV_RUN}" "${KV_NAME}"
      DeleteRegValue HKCU "${KV_RUN_APPROVED}" "${KV_NAME}"
    ${EndIf}
  ${EndIf}
  ; /SETUP: the first-launch setup without a window (app/src/setup/runtime.js); its exit code is the installer's
  ${If} $kvSetup == 1
    DetailPrint "Setting up speech recognition (Python, packages, model)..."
    ExecWait '"$appExe" --setup=headless "--airvibe-data=$kvDataDir"$kvSetupArgs' $R0
    SetErrorLevel $R0
  ${EndIf}
  ${If} $kvRun == 1
  ${AndIf} ${Silent}
    Exec '"$appExe"'
  ${EndIf}
!macroend

!macro customUnInit
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/LANG=" $R1
  ${IfNot} ${Errors}
    StrCpy $LANGUAGE $R1
  ${EndIf}
!macroend

; what AirVibe makes in its data folder (the setup, the engine, the app), then the folder itself if that left it
; empty: a file or folder of the user's stays (an older installer took over a folder that already held files). Every
; file by its name, never by a pattern: "*.log" and "vibe_*.json" took the user's own server.log and vibe_plan.json
!macro kvDeleteOwn
  RMDir /r "$kvDataDir\runtime"
  RMDir /r "$kvDataDir\python"
  RMDir /r "$kvDataDir\cache"
  RMDir /r "$kvDataDir\models"
  RMDir /r "$kvDataDir\undo"
  RMDir /r "$kvDataDir\vibe_audio"
  RMDir /r "$kvDataDir\sessions"
  RMDir /r "$kvDataDir\modes"
  Delete "$kvDataDir\config.toml"
  Delete "$kvDataDir\settings.json"
  Delete "$kvDataDir\vibe.json"
  Delete "$kvDataDir\vocabulary.json"
  Delete "$kvDataDir\overlay.json"
  Delete "$kvDataDir\api-token"
  Delete "$kvDataDir\engine-path"
  Delete "$kvDataDir\engine-advice-shown"
  Delete "$kvDataDir\install-result.json"
  Delete "$kvDataDir\.write-test"
  Delete "$kvDataDir\vibe_sessions.json"
  Delete "$kvDataDir\vibe_state.json"
  Delete "$kvDataDir\dictation_log.jsonl"
  Delete "$kvDataDir\engine.log"
  Delete "$kvDataDir\engine.log.1"
  Delete "$kvDataDir\setup.log"
  Delete "$kvDataDir\vibe_asks.log"
  Delete "$kvDataDir\vibe_asks.log.1"
  Delete "$kvDataDir\${KV_MARK}"
  RMDir "$kvDataDir"
  ${If} ${FileExists} "$kvDataDir\*.*"
  ${AndIfNot} ${Silent}
    MessageBox MB_OK|MB_ICONINFORMATION "$(kvKeptOther)$\r$\n$\r$\n$kvDataDir"
  ${EndIf}
!macroend

!macro customUnInstall
  ; an update uninstalls the old version first (with --updated): nothing of the user's is touched then
  ${IfNot} ${isUpdated}
    ReadRegStr $kvDataDir HKCU "${KV_REG}" "DataDir"
    ${If} $kvDataDir == ""
      !insertmacro kvReadPointer
      StrCpy $kvDataDir $R9
    ${EndIf}
    ; an older installer took "I:" as given: nothing is deleted from such a path
    !insertmacro kvValidDir $kvDataDir
    ${If} $R9 == 0
      StrCpy $kvDataDir "$LOCALAPPDATA\${KV_NAME}"
    ${EndIf}
    ; the agent skill the setup installed (only the copy it marked as its own)
    ${If} ${FileExists} "$kvDataDir\runtime\venv\Scripts\airvibe.exe"
      nsExec::Exec '"$kvDataDir\runtime\venv\Scripts\airvibe.exe" skill uninstall'
      Pop $R0
    ${EndIf}
    DeleteRegValue HKCU "${KV_RUN}" "${KV_NAME}"
    DeleteRegValue HKCU "${KV_RUN_APPROVED}" "${KV_NAME}"
    StrCpy $kvDeleteData 0
    ${GetParameters} $R0
    ClearErrors
    ${GetOptions} $R0 "/DELETEDATA" $R1
    ${IfNot} ${Errors}
      StrCpy $kvDeleteData 1
    ${EndIf}
    ClearErrors
    ${GetOptions} $R0 "--delete-app-data" $R1
    ${IfNot} ${Errors}
      StrCpy $kvDeleteData 1
    ${EndIf}
    ${If} ${FileExists} "$kvDataDir\${KV_MARK}"
      ${If} $kvDeleteData == 0
      ${AndIfNot} ${Silent}
        MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$(kvAskDelete)$\r$\n$\r$\n$kvDataDir" IDNO +2
        StrCpy $kvDeleteData 1
      ${EndIf}
      ${If} $kvDeleteData == 1
        !insertmacro kvDeleteOwn
        RMDir /r "$APPDATA\${KV_NAME}"
      ${EndIf}
    ${EndIf}
    ; the installer's own key goes either way (a kept data folder is found again through the app's pointer, which
    ; stays with it), and the copy of the installer electron-updater keeps
    DeleteRegKey HKCU "${KV_REG}"
    RMDir /r "$LOCALAPPDATA\airvibe-updater"
  ${EndIf}
!macroend
