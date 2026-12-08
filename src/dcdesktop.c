/* Dreamcast display/input service for Microsoft's original CE 2.12 shell. */
#include <windows.h>
#include <keybd.h>
#include <dinput.h>
#include "desktop_adapter.h"

static BYTE g_abPrevious[256];
static DWORD g_dwHostButtons, g_dwHostMouseTick;
static BOOL g_bHostCursorShown;

/* Small RAM-only state record for the host's read-only boot checks. */
typedef struct
{
    DWORD magic1, magic2, polls, devices, sentKeys, acceptedKeys;
    DWORD lastVk, lastDown, diX, diY, gweX, gweY, foreground;
    DWORD leftDown, mouseEdges, returnEvents, freeRAM, totalRAM, explorerExit;
    DWORD shift, rawReturn;
    DWORD framebufferPA, framebufferPitch, framebufferWidth, framebufferHeight;
    DWORD diagnosticEnabled, command, arg1, arg2, arg3, arg4;
    DWORD result, error, childPid, childExit;
    WCHAR foregroundTitle[128], path[128];
} DESKTOP_STATE;
volatile DESKTOP_STATE g_DesktopState = {0xDC2125A5, 0x5A523144};

static void SendKey(UINT vk, BOOL down, BOOL repeat, UINT ch, UINT shift)
{
    UINT flags = down ? KeyStateDownFlag : 0;
    if (repeat)
        flags |= KeyStatePrevDownFlag;
    if (!down || !ch)
    {
        shift |= KeyShiftNoCharacterFlag;
        ch = 0;
    }
    g_DesktopState.sentKeys++;
    g_DesktopState.lastVk = vk;
    g_DesktopState.lastDown = down;
    g_DesktopState.shift = shift;
    if (vk == VK_RETURN && down)
        g_DesktopState.returnEvents++;
    /* Menu navigation must pass through GWES's system input queue. */
    if (!ch || vk == VK_RETURN || vk == VK_TAB || vk == VK_BACK)
        keybd_event((BYTE)vk, 0, down ? 0 : KEYEVENTF_KEYUP, 0);
    else if (PostKeybdMessage((HWND)-1, vk, flags, 1, &shift, &ch))
        g_DesktopState.acceptedKeys++;
}

static void OpenStartMenu(void)
{
    HWND bar = FindWindowW(L"HHTaskBar", NULL);
    HWND target;
    RECT bounds;
    POINT point;
    LPARAM position;
    if (!bar || !GetWindowRect(bar, &bounds))
        return;
    SetForegroundWindow(bar);
    point.x = bounds.left + 20;
    point.y = bounds.top + 10;
    target = WindowFromPoint(point);
    if (!target)
        target = bar;
    ScreenToClient(target, &point);
    position = MAKELPARAM(point.x, point.y);
    PostMessageW(target, WM_LBUTTONDOWN, MK_LBUTTON, position);
    PostMessageW(target, WM_LBUTTONUP, 0, position);
}

static void TapKey(UINT vk)
{
    if (vk == VK_LWIN)
    {
        OpenStartMenu();
        return;
    }
    SendKey(vk, TRUE, FALSE, 0, 0);
    SendKey(vk, FALSE, FALSE, 0, 0);
}

#ifdef CE_DESKTOP_DIAGNOSTICS
/* Test-build mailbox: host-side checks never need to focus a Windows window. */
static HANDLE g_hDiagnosticChild;
typedef struct
{
    DWORD hwnd, pid, tid, style, visible, owner;
    RECT bounds;
    WCHAR className[64], title[128];
} DIAGNOSTIC_WINDOW;
typedef struct
{
    DWORD magic1, magic2, generation, count, total;
    DIAGNOSTIC_WINDOW windows[64];
} DIAGNOSTIC_WINDOWS;
static volatile DIAGNOSTIC_WINDOWS g_DiagnosticWindows = {0xDC2127A5, 0x5A57494E};
static volatile struct
{
    DWORD magic1, magic2, generation, bytes;
    BYTE data[4096];
} g_DiagnosticFile = {0xDC212FA5, 0x5A46494C};

static BOOL CALLBACK DiagnosticWindow(HWND window, LPARAM parameter)
{
    DIAGNOSTIC_WINDOW *record;
    g_DiagnosticWindows.total++;
    if (g_DiagnosticWindows.count >= 64)
        return TRUE;
    record = (DIAGNOSTIC_WINDOW *)&g_DiagnosticWindows.windows[g_DiagnosticWindows.count++];
    memset(record, 0, sizeof(*record));
    record->hwnd = (DWORD)window;
    record->tid = GetWindowThreadProcessId(window, &record->pid);
    record->style = GetWindowLongW(window, GWL_STYLE);
    record->visible = IsWindowVisible(window);
    record->owner = (DWORD)GetWindow(window, GW_OWNER);
    GetWindowRect(window, &record->bounds);
    GetClassNameW(window, record->className, 64);
    GetWindowTextW(window, record->title, 128);
    return TRUE;
}

static void PollDiagnostic(void)
{
    DWORD command = g_DesktopState.command;
    DWORD result = 0, error = 0;
    if (g_hDiagnosticChild)
        GetExitCodeProcess(g_hDiagnosticChild, (DWORD *)&g_DesktopState.childExit);
    if (!command || command == 8)
        return;
    SetLastError(0);
    if (command == 1)
    {
        PROCESS_INFORMATION child;
        LPCWSTR arguments = NULL;
        memset(&child, 0, sizeof(child));
        if (g_DesktopState.arg1 == 1)
            arguments = L"-home";
        else if (g_DesktopState.arg1 == 2)
            arguments = L"file:\\windows\\default.htm";
        else if (g_DesktopState.arg1 == 3)
            arguments = L"about:blank";
        result = CreateProcessW((LPCWSTR)g_DesktopState.path, (LPWSTR)arguments,
                    NULL, NULL, FALSE, 0, NULL, NULL, NULL, &child);
        error = GetLastError();
        if (result)
        {
            if (g_hDiagnosticChild)
                CloseHandle(g_hDiagnosticChild);
            g_hDiagnosticChild = child.hProcess;
            CloseHandle(child.hThread);
            g_DesktopState.childPid = child.dwProcessId;
            g_DesktopState.childExit = STILL_ACTIVE;
        }
    }
    else if (command == 2)
    {
        HMODULE module = LoadLibraryW((LPCWSTR)g_DesktopState.path);
        result = (DWORD)module;
        error = GetLastError();
        if (module)
            FreeLibrary(module);
    }
    else if (command == 3)
    {
        result = GetFileAttributesW((LPCWSTR)g_DesktopState.path);
        error = GetLastError();
    }
    else if (command == 4)
    {
        SendKey(g_DesktopState.arg1, g_DesktopState.arg2, FALSE,
                g_DesktopState.arg3, g_DesktopState.arg4);
        result = 1;
    }
    else if (command == 5)
    {
        DesktopSetCursor(g_DesktopState.arg1, g_DesktopState.arg2);
        result = 1;
    }
    else if (command == 6)
    {
        mouse_event(g_DesktopState.arg1, 0, 0, 0, 0);
        result = 1;
    }
    else if (command == 7)
    {
        HWND window = g_DesktopState.arg1 ? (HWND)g_DesktopState.arg1 : GetForegroundWindow();
        result = PostMessageW(window, WM_CLOSE, 0, 0);
        error = GetLastError();
    }
    else if (command == 9)
    {
        g_DiagnosticWindows.count = 0;
        g_DiagnosticWindows.total = 0;
        result = EnumWindows(DiagnosticWindow, 0);
        error = GetLastError();
        g_DiagnosticWindows.generation++;
    }
    else if (command == 10)
    {
        result = SetForegroundWindow((HWND)g_DesktopState.arg1);
        error = GetLastError();
    }
    else if (command == 11)
    {
        static LPCWSTR symbols[] = {L"PieLoadRegistrySettings", L"ReadFromURLFile",
                                    L"WriteURLFile", L"DllGetClassObject"};
        HMODULE module = LoadLibraryW((LPCWSTR)g_DesktopState.path);
        error = GetLastError();
        if (module)
        {
            if (g_DesktopState.arg1 < 4)
            {
                SetLastError(0);
                result = (DWORD)GetProcAddressW(module, symbols[g_DesktopState.arg1]);
                error = GetLastError();
            }
            FreeLibrary(module);
        }
    }
    else if (command == 12)
    {
        HANDLE file = CreateFileW((LPCWSTR)g_DesktopState.path, GENERIC_READ,
                                 FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
        error = GetLastError();
        g_DiagnosticFile.bytes = 0;
        if (file != INVALID_HANDLE_VALUE)
        {
            SetFilePointer(file, g_DesktopState.arg1, NULL, FILE_BEGIN);
            result = ReadFile(file, (LPVOID)g_DiagnosticFile.data, sizeof(g_DiagnosticFile.data),
                              (DWORD *)&g_DiagnosticFile.bytes, NULL);
            error = GetLastError();
            CloseHandle(file);
        }
        g_DiagnosticFile.generation++;
    }
    g_DesktopState.result = result;
    g_DesktopState.error = error;
    g_DesktopState.command = 0;
}
#endif

static void PollKeyboard(void)
{
    BYTE keys[256];
    DesktopKeyboardState(keys);
    g_DesktopState.rawReturn = keys[DIK_RETURN];
    /* Sega's MAPLE.DLL already forwards keyboard events to GWES. */
    if ((keys[DIK_F12] & 0x80) && !(g_abPrevious[DIK_F12] & 0x80))
        OpenStartMenu();
    memcpy(g_abPrevious, keys, sizeof(keys));
}

/* Normal-build input mailbox. It accepts pointer input only, never paths or code. */
static BOOL PollHostMouse(void)
{
    DWORD buttons;
    int x, y, wheel;
    if (g_DesktopState.command != 8)
        return FALSE;
    x = (int)g_DesktopState.arg1;
    y = (int)g_DesktopState.arg2;
    buttons = g_DesktopState.arg3;
    wheel = (int)g_DesktopState.arg4;
    if (x < 0 || x >= 640 || y < 0 || y >= 480 || buttons > 7 ||
        wheel < -12000 || wheel > 12000)
    {
        g_DesktopState.result = 0;
        g_DesktopState.error = ERROR_INVALID_PARAMETER;
        return TRUE;
    }
    if (!g_bHostCursorShown)
    {
        SetCursor(LoadCursorW(NULL, IDC_ARROW));
        ShowCursor(TRUE);
        g_bHostCursorShown = TRUE;
    }
    DesktopSetCursor(x, y);
    g_dwHostButtons = buttons;
    g_dwHostMouseTick = GetTickCount();
    g_DesktopState.result = 1;
    g_DesktopState.error = 0;
    return TRUE;
}

static void PollInput(void)
{
    static int previousX = -1, previousY = -1, previousDown;
    static DWORD previousHostButtons;
    int x, y, down;
    DWORD vk, changed;
    BOOL hostMessage;
    POINT point;
    DesktopInputUpdate();
    g_DesktopState.polls++;
    g_DesktopState.devices = DesktopDeviceInfo();
    PollKeyboard();
    hostMessage = PollHostMouse();
    if (g_dwHostButtons && GetTickCount() - g_dwHostMouseTick > 1500)
        g_dwHostButtons = 0;
    DesktopInputCursor(&x, &y);
    g_DesktopState.diX = x;
    g_DesktopState.diY = y;
    if (x != previousX || y != previousY)
    {
        /* GWES expects absolute positions normalized to 0..65535. */
        mouse_event(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                    (DWORD)x * 65535 / 639, (DWORD)y * 65535 / 479, 0, 0);
        previousX = x;
        previousY = y;
    }
    down = DesktopPointerDown() || (g_dwHostButtons & 1);
    if (down != previousDown)
    {
        mouse_event(down ? MOUSEEVENTF_LEFTDOWN : MOUSEEVENTF_LEFTUP, 0, 0, 0, 0);
        g_DesktopState.mouseEdges++;
        previousDown = down;
    }
    changed = previousHostButtons ^ g_dwHostButtons;
    if (changed & 2)
    {
        mouse_event(g_dwHostButtons & 2 ? MOUSEEVENTF_RIGHTDOWN : MOUSEEVENTF_RIGHTUP,
                    0, 0, 0, 0);
        g_DesktopState.mouseEdges++;
    }
    if (changed & 4)
    {
        mouse_event(g_dwHostButtons & 4 ? MOUSEEVENTF_MIDDLEDOWN : MOUSEEVENTF_MIDDLEUP,
                    0, 0, 0, 0);
        g_DesktopState.mouseEdges++;
    }
    previousHostButtons = g_dwHostButtons;
    if (hostMessage && g_DesktopState.result && g_DesktopState.arg4)
    {
        HWND target;
        point.x = x;
        point.y = y;
        target = WindowFromPoint(point);
        if (target)
            PostMessageW(target, 0x020A /* WM_MOUSEWHEEL */,
                         MAKEWPARAM(g_dwHostButtons & 1 ? MK_LBUTTON : 0,
                                    (int)g_DesktopState.arg4), MAKELPARAM(x, y));
    }
    if (DesktopContextClick())
    {
        mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0);
        mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0);
    }
    while (DesktopPadKey(&vk))
        TapKey(vk);
    GetCursorPos(&point);
    g_DesktopState.gweX = point.x;
    g_DesktopState.gweY = point.y;
    g_DesktopState.foreground = (DWORD)GetForegroundWindow();
    GetWindowTextW(GetForegroundWindow(), (LPWSTR)g_DesktopState.foregroundTitle, 128);
    g_DesktopState.leftDown = down;
    if (hostMessage)
        g_DesktopState.command = 0;
}

#ifdef CE_DESKTOP_XPLORER
#define DESKTOP_SHELL_PATH L"\\Windows\\xplorer.exe"
#define DESKTOP_SHELL_ARGS NULL
#define DESKTOP_SHELL_STARTED L"DCDESKTOP: xplorer test shell launched\r\n"
#else
#define DESKTOP_SHELL_PATH L"\\Windows\\explorer.exe"
#define DESKTOP_SHELL_ARGS L"50"
#define DESKTOP_SHELL_STARTED L"DCDESKTOP: original Microsoft Explorer launched\r\n"
#endif

int WINAPI WinMainCRTStartup(void)
{
    PROCESS_INFORMATION process;
    MEMORYSTATUS memory;
    MSG message;
    DWORD lastReport;
    WCHAR text[160];

    OutputDebugStringW(L"DCDESKTOP: CE 2.12 SH4 display/input service starting\r\n");
    if (!DesktopGfxInit())
    {
        OutputDebugStringW(L"DCDESKTOP: framebuffer/PVR initialization FAILED\r\n");
        return 10;
    }
    DesktopInputInit();
    DesktopGfxInfo((DWORD *)&g_DesktopState.framebufferPA);
#ifdef CE_DESKTOP_DIAGNOSTICS
    g_DesktopState.diagnosticEnabled = 1;
#endif
    memset(&process, 0, sizeof(process));
    if (!CreateProcessW(DESKTOP_SHELL_PATH, DESKTOP_SHELL_ARGS, NULL, NULL,
                        FALSE, 0, NULL, NULL, NULL, &process))
    {
        wsprintfW(text, L"DCDESKTOP: shell CreateProcess FAILED error=%u\r\n",
                  GetLastError());
        OutputDebugStringW(text);
        return 11;
    }
    CloseHandle(process.hThread);
    SetCursor(LoadCursor(NULL, IDC_ARROW));
    ShowCursor(TRUE);
    OutputDebugStringW(DESKTOP_SHELL_STARTED);
    lastReport = GetTickCount();
    for (;;)
    {
        while (PeekMessageW(&message, NULL, 0, 0, PM_REMOVE))
        {
            if (message.message == WM_QUIT)
                return 0;
            TranslateMessage(&message);
            DispatchMessageW(&message);
        }
#ifdef CE_DESKTOP_DIAGNOSTICS
        PollDiagnostic();
#endif
        PollInput();
        DesktopGfxPresent();
        if (GetTickCount() - lastReport >= 5000)
        {
            DWORD exitCode = STILL_ACTIVE;
            memset(&memory, 0, sizeof(memory));
            memory.dwLength = sizeof(memory);
            GlobalMemoryStatus(&memory);
            GetExitCodeProcess(process.hProcess, &exitCode);
            g_DesktopState.freeRAM = memory.dwAvailPhys;
            g_DesktopState.totalRAM = memory.dwTotalPhys;
            g_DesktopState.explorerExit = exitCode;
            wsprintfW(text, L"DCDESKTOP: Explorer exit=%08x freeRAM=%u totalRAM=%u\r\n",
                      exitCode, memory.dwAvailPhys, memory.dwTotalPhys);
            OutputDebugStringW(text);
            lastReport = GetTickCount();
        }
        Sleep(1);
    }
}
