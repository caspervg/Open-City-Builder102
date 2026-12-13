; Open City Builder's Windows installer: per user, no administrator prompt, built on Linux by
; packaging/build-windows-release.sh from the same files as the zip.
;   Installs to %LOCALAPPDATA%\Programs\Open City Builder, adds a Start menu shortcut (and a desktop one when ticked) to the
;   launcher, and registers an uninstaller under Apps & Features. Uninstalling removes the program only: saved cities
;   (Documents\SimCity 4) and the launcher's settings (%APPDATA%\Open City Builder) stay, as they are the player's.
; Defines given by the build script: VERSION (x.y.z), PAYLOAD (folder holding the zip's files), ICON, OUTFILE.

Unicode true
SetCompressor /SOLID lzma
RequestExecutionLevel user
ManifestDPIAware true

!include "MUI2.nsh"

!define APPNAME "Open City Builder"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenCityBuilder"

Name "${APPNAME}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\${APPNAME}"
InstallDirRegKey HKCU "${UNINSTKEY}" "InstallLocation"
BrandingText "${APPNAME} ${VERSION}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "FileDescription" "${APPNAME} installer"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "codingncaffeine"

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_ABORTWARNING
!define MUI_COMPONENTSPAGE_NODESC
!define MUI_FINISHPAGE_RUN "$INSTDIR\open-city-builder.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start Open City Builder"

!insertmacro MUI_PAGE_LICENSE "${PAYLOAD}\LICENSE.txt"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

; The program's files, by name: an upgrade replaces exactly these and an uninstall removes exactly these.
!macro ProgramFiles ACTION
  ${ACTION} "$INSTDIR\open-city-builder.exe"
  ${ACTION} "$INSTDIR\sc4_game.exe"
  ${ACTION} "$INSTDIR\av_libglesv2.dll"
  ${ACTION} "$INSTDIR\libHarfBuzzSharp.dll"
  ${ACTION} "$INSTDIR\libSkiaSharp.dll"
  ${ACTION} "$INSTDIR\LICENSE.txt"
!macroend

Section "Open City Builder" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"
  File "${PAYLOAD}\open-city-builder.exe"
  File "${PAYLOAD}\sc4_game.exe"
  File "${PAYLOAD}\av_libglesv2.dll"
  File "${PAYLOAD}\libHarfBuzzSharp.dll"
  File "${PAYLOAD}\libSkiaSharp.dll"
  File "${PAYLOAD}\LICENSE.txt"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${APPNAME}.lnk" "$INSTDIR\open-city-builder.exe"
  ; the launcher's window (game folder, save folder, logs, diagnostics) without starting the game
  CreateShortcut "$SMPROGRAMS\${APPNAME} Folders.lnk" "$INSTDIR\open-city-builder.exe" "--choose-game"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "Publisher" "codingncaffeine"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayIcon" "$INSTDIR\open-city-builder.exe"
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1
SectionEnd

Section /o "Desktop shortcut" SecDesktop
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\open-city-builder.exe"
SectionEnd

Section "Uninstall"
  !insertmacro ProgramFiles Delete
  Delete "$INSTDIR\uninstall.exe"
  Delete "$SMPROGRAMS\${APPNAME}.lnk"
  Delete "$SMPROGRAMS\${APPNAME} Folders.lnk"
  Delete "$DESKTOP\${APPNAME}.lnk"
  RMDir "$INSTDIR"   ; only when empty: anything else the player put there stays
  DeleteRegKey HKCU "${UNINSTKEY}"
SectionEnd
