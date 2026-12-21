; Instalador do MB PrintCenter (Inno Setup 6)
; Compilado pelo GitHub Actions: iscc /DAppVersion=x.y.z installer\mbprintcenter.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{3F47B241-AA90-44F1-9B1C-1D86F80E22CA}
AppName=MB PrintCenter
AppVersion={#AppVersion}
AppPublisher=MB
DefaultDirName={autopf}\MB PrintCenter
DefaultGroupName=MB PrintCenter
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=MBPrintCenter-Instalador-{#AppVersion}
SetupIconFile=..\assets\icone.ico
UninstallDisplayIcon={app}\MBPrintCenter.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos:"

[Files]
Source: "..\dist\MBPrintCenter\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\MB PrintCenter"; Filename: "{app}\MBPrintCenter.exe"
Name: "{group}\MB PrintCenter (demonstração)"; Filename: "{app}\MBPrintCenter.exe"; Parameters: "--demo --porta 47632"
Name: "{group}\MB PrintCenter - Gerar diagnóstico"; Filename: "{app}\MBPrintCenter.exe"; Parameters: "--diagnostico area-de-trabalho"
Name: "{autodesktop}\MB PrintCenter"; Filename: "{app}\MBPrintCenter.exe"; Tasks: desktopicon

[Run]
; Liga o registro de impressões do Windows (vem desligado de fábrica) e aumenta para 50 MB.
Filename: "{sys}\wevtutil.exe"; Parameters: "sl ""Microsoft-Windows-PrintService/Operational"" /e:true /ms:52428800"; Flags: runhidden; StatusMsg: "Ligando o registro de impressões do Windows..."
Filename: "{app}\MBPrintCenter.exe"; Description: "Abrir o MB PrintCenter agora"; Flags: nowait postinstall skipifsilent runasoriginaluser
