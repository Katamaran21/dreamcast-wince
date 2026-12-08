/* CE 3.0 bring-up service. All runtime state and diagnostics remain in guest RAM. */
#include <windows.h>
#include <keybd.h>
#include <shellapi.h>

/* Keep the tested host pointer protocol compatible with the CE 2.12 helper. */
typedef struct {
    DWORD magic1, magic2, polls, devices, sentKeys, acceptedKeys;
    DWORD lastVk, lastDown, diX, diY, gweX, gweY, foreground;
    DWORD leftDown, mouseEdges, returnEvents, freeRAM, totalRAM, explorerExit;
    DWORD shift, rawReturn;
    DWORD framebufferPA, framebufferPitch, framebufferWidth, framebufferHeight;
    DWORD diagnosticEnabled, command, arg1, arg2, arg3, arg4;
    DWORD result, error, childPid, childExit;
    WCHAR foregroundTitle[128], path[128];
} DESKTOP_STATE;
volatile DESKTOP_STATE dcCe3Desktop = {0xDC2125A5, 0x5A523144};
volatile DWORD dcCe3Version[8] = {0xc3dcc002, 0, 0, 0, 0, 0, 0, 0};

typedef struct {
    DWORD hwnd, pid, tid, style, visible, owner;
    RECT bounds;
    WCHAR className[64], title[128];
} WINDOW_RECORD;
static volatile struct {
    DWORD magic1, magic2, generation, count, total;
    WINDOW_RECORD windows[64];
} dcWindows = {0xDC2127A5, 0x5A57494E};
static volatile struct {
    DWORD magic1, magic2, generation, bytes;
    BYTE data[4096];
} dcFile = {0xDC212FA5, 0x5A46494C};
static HANDLE s_child;
static DWORD s_buttons, s_pointerTick;
static DWORD s_todayReadyTick, s_todayAttemptTick;
static BOOL s_todayActivated;

/* Original Jornada shell32!HHTaskBar routes WM_COMMAND 1003 to its Today
 * activation handler (0x1BC5E in this checked donor).  Queue the same command
 * after startup; Today is an internal shell view, not an executable filename. */
static BOOL ActivateToday(void)
{
    HWND taskbar = FindWindowW(L"HHTaskBar", NULL);
    if (!taskbar) { SetLastError(ERROR_NOT_READY); return FALSE; }
    return PostMessageW(taskbar, WM_COMMAND, 1003, 0);
}

static void StartupToday(DWORD shellPid)
{
    HWND desktop;
    DWORD pid = 0, tick;
    WCHAR text[128];
    if (s_todayActivated) return;
    desktop = FindWindowW(L"DesktopExplorerWindow", NULL);
    if (!desktop || !FindWindowW(L"MSPOutlook", NULL)) return;
    GetWindowThreadProcessId(desktop, &pid);
    if (pid != shellPid) return;
    tick = GetTickCount();
    if (!s_todayReadyTick) { s_todayReadyTick = tick; return; }
    if (tick - s_todayReadyTick < 500 ||
        (s_todayAttemptTick && tick - s_todayAttemptTick < 1000)) return;
    s_todayAttemptTick = tick;
    SetLastError(0);
    s_todayActivated = ActivateToday();
    wsprintfW(text, L"DC PPC2000: original Today startup=%u error=%u\r\n",
              s_todayActivated, GetLastError());
    OutputDebugStringW(text);
}

static BOOL CALLBACK RecordWindow(HWND window, LPARAM parameter)
{
    WINDOW_RECORD *record;
    (void)parameter;
    dcWindows.total++;
    if (dcWindows.count >= 64) return TRUE;
    record = (WINDOW_RECORD *)&dcWindows.windows[dcWindows.count++];
    memset(record, 0, sizeof(*record));
    record->hwnd = (DWORD)window;
    record->tid = GetWindowThreadProcessId(window, &record->pid);
    record->style = GetWindowLongW(window, GWL_STYLE);
    record->visible = IsWindowVisible(window);
    record->owner = (DWORD)GetWindow(window, GW_OWNER);
    GetWindowRect(window, &record->bounds);
    GetClassNameW(window, record->className, 64);
    /* CE GetWindowText sends WM_GETTEXT to the target thread.  The original
     * taskbar doesn't service that request while its Start menu is open. */
    if (record->pid == GetCurrentProcessId()) GetWindowTextW(window, record->title, 128);
    return TRUE;
}

static void SetPointer(int x, int y)
{
    if (x < 0) x = 0; if (x > 239) x = 239;
    if (y < 0) y = 0; if (y > 319) y = 319;
    mouse_event(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                (DWORD)x * 65535 / 239, (DWORD)y * 65535 / 319, 0, 0);
    dcCe3Desktop.diX = x; dcCe3Desktop.diY = y;
}

static void SetButtons(DWORD buttons)
{
    DWORD changed = s_buttons ^ buttons;
    if (changed & 1) mouse_event(buttons & 1 ? MOUSEEVENTF_LEFTDOWN : MOUSEEVENTF_LEFTUP, 0, 0, 0, 0);
    if (changed & 2) mouse_event(buttons & 2 ? MOUSEEVENTF_RIGHTDOWN : MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0);
    if (changed & 4) mouse_event(buttons & 4 ? MOUSEEVENTF_MIDDLEDOWN : MOUSEEVENTF_MIDDLEUP, 0, 0, 0, 0);
    if (changed) dcCe3Desktop.mouseEdges++;
    s_buttons = buttons;
    dcCe3Desktop.leftDown = (buttons & 1) != 0;
}

static void Command(void)
{
    DWORD command = dcCe3Desktop.command, result = 0, error = 0;
    if (!command) return;
    SetLastError(0);
    if (command == 1) {
        PROCESS_INFORMATION child;
        memset(&child, 0, sizeof(child));
        result = CreateProcessW((LPCWSTR)dcCe3Desktop.path, NULL, NULL, NULL, FALSE, 0, NULL, NULL, NULL, &child);
        error = GetLastError();
        if (result) {
            if (s_child) CloseHandle(s_child);
            s_child = child.hProcess;
            CloseHandle(child.hThread);
            dcCe3Desktop.childPid = child.dwProcessId;
            dcCe3Desktop.childExit = STILL_ACTIVE;
        }
    } else if (command == 2) {
        HMODULE module = LoadLibraryW((LPCWSTR)dcCe3Desktop.path);
        result = (DWORD)module; error = GetLastError();
        if (module) FreeLibrary(module);
    } else if (command == 3) {
        result = GetFileAttributesW((LPCWSTR)dcCe3Desktop.path); error = GetLastError();
    } else if (command == 4) {
        UINT ch = dcCe3Desktop.arg3, shift = dcCe3Desktop.arg4;
        UINT vk = dcCe3Desktop.arg1;
        BOOL down = dcCe3Desktop.arg2 != 0;
        if (!ch || vk == VK_RETURN || vk == VK_TAB || vk == VK_BACK)
            keybd_event((BYTE)vk, 0, down ? 0 : KEYEVENTF_KEYUP, 0);
        else result = PostKeybdMessage((HWND)-1, vk, down ? KeyStateDownFlag : 0, 1, &shift, &ch);
        dcCe3Desktop.sentKeys++; dcCe3Desktop.lastVk = vk; dcCe3Desktop.lastDown = down;
        if (down && vk == VK_RETURN) dcCe3Desktop.returnEvents++;
        result = 1;
    } else if (command == 5) {
        SetPointer((int)dcCe3Desktop.arg1, (int)dcCe3Desktop.arg2); result = 1;
    } else if (command == 6) {
        mouse_event(dcCe3Desktop.arg1, 0, 0, 0, 0); result = 1;
    } else if (command == 8) {
        int x = (int)dcCe3Desktop.arg1, y = (int)dcCe3Desktop.arg2;
        DWORD buttons = dcCe3Desktop.arg3;
        int wheel = (int)dcCe3Desktop.arg4;
        if (x < 0 || x > 639 || y < 0 || y > 479 || buttons > 7 || wheel < -12000 || wheel > 12000)
            error = ERROR_INVALID_PARAMETER;
        else {
            POINT point; HWND window;
            SetCursor(LoadCursorW(NULL, IDC_ARROW));
            if (x < 140 || x >= 500) { SetButtons(0); result = 1; }
            else {
            x = (x - 140) * 2 / 3; y = y * 2 / 3;
            SetPointer(x, y); SetButtons(buttons);
            s_pointerTick = GetTickCount();
            if (wheel) {
                point.x = x; point.y = y; window = WindowFromPoint(point);
                if (window) PostMessageW(window, 0x020a, MAKEWPARAM(buttons & 1 ? MK_LBUTTON : 0, wheel), MAKELPARAM(x, y));
            }
            result = 1;
            }
        }
    } else if (command == 9) {
        dcWindows.count = dcWindows.total = 0;
        EnumWindows(RecordWindow, 0); dcWindows.generation++; result = 1;
    } else if (command == 10) {
        result = SetForegroundWindow((HWND)dcCe3Desktop.arg1); error = GetLastError();
    } else if (command == 11) {
        if (s_child) {
            result = TerminateProcess(s_child, 0); error = GetLastError();
        } else error = ERROR_INVALID_HANDLE;
    } else if (command == 12) {
        HANDLE file = CreateFileW((LPCWSTR)dcCe3Desktop.path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                  NULL, OPEN_EXISTING, 0, NULL);
        error = GetLastError(); dcFile.bytes = 0;
        if (file != INVALID_HANDLE_VALUE) {
            SetFilePointer(file, dcCe3Desktop.arg1, NULL, FILE_BEGIN);
            result = ReadFile(file, (LPVOID)dcFile.data, sizeof(dcFile.data), (LPDWORD)&dcFile.bytes, NULL);
            error = GetLastError(); CloseHandle(file);
        }
        dcFile.generation++;
    } else if (command == 13) {
        SHELLEXECUTEINFO execute;
        memset(&execute, 0, sizeof(execute));
        execute.cbSize = sizeof(execute);
        execute.fMask = SEE_MASK_FLAG_NO_UI | SEE_MASK_NOCLOSEPROCESS;
        execute.lpFile = (LPCWSTR)dcCe3Desktop.path;
        execute.nShow = SW_SHOW;
        result = ShellExecuteEx(&execute); error = GetLastError();
        if (result && execute.hProcess) {
            if (s_child) CloseHandle(s_child);
            s_child = execute.hProcess;
            dcCe3Desktop.childPid = 0;
            dcCe3Desktop.childExit = STILL_ACTIVE;
        }
    } else if (command == 14) {
        result = PostMessageW((HWND)dcCe3Desktop.arg1, dcCe3Desktop.arg2,
                              dcCe3Desktop.arg3, dcCe3Desktop.arg4);
        error = GetLastError();
    } else error = ERROR_INVALID_FUNCTION;
    dcCe3Desktop.result = result; dcCe3Desktop.error = error;
    dcCe3Desktop.command = 0;
}

int WINAPI WinMain(HINSTANCE instance, HINSTANCE previous, LPWSTR commandLine, int show)
{
    PROCESS_INFORMATION shell;
    OSVERSIONINFOW version;
    MEMORYSTATUS memory;
    MSG message;
    DWORD lastReport = 0, started = 0;
    WCHAR text[256];
    (void)instance; (void)previous; (void)show;
    OutputDebugStringW(L"DC PPC2000: graphics/input test service starting\r\n");
    memset(&version, 0, sizeof(version)); version.dwOSVersionInfoSize = sizeof(version);
    GetVersionExW(&version);
    dcCe3Version[1] = version.dwMajorVersion; dcCe3Version[2] = version.dwMinorVersion;
    dcCe3Version[3] = version.dwBuildNumber;
    dcCe3Desktop.framebufferPA = 0x05000000;
    dcCe3Desktop.framebufferPitch = 1280;
    dcCe3Desktop.framebufferWidth = 640; dcCe3Desktop.framebufferHeight = 480;
    dcCe3Desktop.diagnosticEnabled = 1;
    memset(&shell, 0, sizeof(shell));
    if (!CreateProcessW(L"\\Windows\\shell32.exe", NULL, NULL, NULL, FALSE, 0, NULL, NULL, NULL, &shell)) {
        dcCe3Version[4] = GetLastError();
        wsprintfW(text, L"DC PPC2000: Pocket PC shell32 launch failed, error=%u\r\n", dcCe3Version[4]);
        OutputDebugStringW(text); return 11;
    }
    CloseHandle(shell.hThread);
    dcCe3Version[5] = shell.dwProcessId;
    dcCe3Desktop.explorerExit = STILL_ACTIVE;
    SetCursor(LoadCursorW(NULL, IDC_ARROW)); ShowCursor(TRUE);
    while (commandLine && *commandLine >= L'0' && *commandLine <= L'9')
        started = started * 10 + (*commandLine++ - L'0');
    if (started) SignalStarted(started);
    for (;;) {
        while (PeekMessageW(&message, NULL, 0, 0, PM_REMOVE)) {
            if (message.message == WM_QUIT) return 0;
            TranslateMessage(&message); DispatchMessageW(&message);
        }
        Command(); dcCe3Desktop.polls++;
        StartupToday(shell.dwProcessId);
        if (s_buttons && GetTickCount() - s_pointerTick > 1500) SetButtons(0);
        if (s_child) GetExitCodeProcess(s_child, (LPDWORD)&dcCe3Desktop.childExit);
        {
            POINT point;
            GetCursorPos(&point); dcCe3Desktop.gweX = point.x; dcCe3Desktop.gweY = point.y;
            dcCe3Desktop.foreground = (DWORD)GetForegroundWindow();
            dcCe3Desktop.foregroundTitle[0] = 0;
        }
        if (!lastReport || GetTickCount() - lastReport >= 5000) {
            DWORD exitCode = STILL_ACTIVE;
            memset(&memory, 0, sizeof(memory)); memory.dwLength = sizeof(memory);
            GlobalMemoryStatus(&memory); GetExitCodeProcess(shell.hProcess, &exitCode);
            dcCe3Desktop.freeRAM = memory.dwAvailPhys; dcCe3Desktop.totalRAM = memory.dwTotalPhys;
            dcCe3Desktop.explorerExit = exitCode;
            wsprintfW(text, L"DC PPC2000: CE=%u.%u build=%u Pocket PC shell32Exit=%u freeRAM=%u totalRAM=%u\r\n",
                      version.dwMajorVersion, version.dwMinorVersion, version.dwBuildNumber,
                      exitCode, memory.dwAvailPhys, memory.dwTotalPhys);
            OutputDebugStringW(text); lastReport = GetTickCount();
        }
        Sleep(10);
    }
}
