/* Minimal Dreamcast OAL for the CE 3.0 SH-4 kernel bring-up in Flycast. */
#include <windows.h>
#include <nkintr.h>
#include <winioctl.h>
#include <pkfuncs.h>

#define REG8(a)  (*(volatile BYTE *)(a))
#define REG16(a) (*(volatile WORD *)(a))
#define REG32(a) (*(volatile DWORD *)(a))
#define TMU_BASE 0xffd80000UL
#define PERIPHERAL_CLOCK_HZ 50000000UL
#define TIMER_CLOCK_HZ (PERIPHERAL_CLOCK_HZ / 16)
#define TIMER_COUNTS_MS (TIMER_CLOCK_HZ / 1000)

extern volatile DWORD CurMSec;
extern volatile DWORD DiffMSec;
extern DWORD InterruptTable[];
extern BYTE IntrPrio[];
extern void TimerISR(void);
void InitClock(void);

DWORD OEMClockFreq = TIMER_CLOCK_HZ;
DWORD SH4CacheLines = 512;
int NoPPFS = 1;
int (*PKDInit)(void) = NULL;
volatile DWORD dcCe3State[8] = {0xc3dcc001, 0, 32, 0, 0, 0, 0, 0};
/* Retain serial diagnostics even when Flycast has no visible console. */
volatile struct {
    DWORD magic, capacity, written;
    BYTE bytes[16384];
} dcCe3Serial = {0xc3dcc003, 16384, 0};
static SYSTEMTIME s_time = {2000, 1, 6, 1, 12, 0, 0, 0};
static DWORD s_timeTick;

void OEMInitDebugSerial(void)
{
    REG16(0xffe80008) = 0;      /* SCSCR */
    REG16(0xffe80018) = 6;      /* SCFCR, reset FIFOs */
    REG16(0xffe80000) = 0;      /* SCSMR */
    REG8(0xffe80004) = 13;      /* SCBRR, about 115200 baud */
    REG16(0xffe80018) = 0;
    REG16(0xffe80010) = 0x60;   /* SCFSR, transmitter empty */
    REG16(0xffe80008) = 0x30;
    dcCe3State[1] = 1;
}

void OEMWriteDebugByte(BYTE ch)
{
    DWORD limit = 100000;
    DWORD position = dcCe3Serial.written;
    /* Preserve the first failure if an exception repeats indefinitely. */
    if (position < sizeof(dcCe3Serial.bytes)) {
        dcCe3Serial.bytes[position] = ch;
        dcCe3Serial.written = position+1;
    }
    while (!(REG16(0xffe80010) & 0x20) && --limit) {}
    if (!limit) return;
    REG8(0xffe8000c) = ch;
    REG16(0xffe80010) &= ~0x60;
}

void OEMWriteDebugString(unsigned short *text)
{
    while (*text) OEMWriteDebugByte((BYTE)*text++);
}

int OEMReadDebugByte(void) { return OEM_DEBUG_READ_NODATA; }
void OEMClearDebugCommError(void) {}
int OEMParallelPortGetByte(void) { return OEM_DEBUG_READ_NODATA; }
void OEMParallelPortSendByte(BYTE ch) { (void)ch; }
void OEMWriteDebugLED(WORD index, DWORD value) { (void)index; (void)value; }

void OEMInit(void)
{
    /* No ODO FPGA, RTC or board memory-controller initialization on Dreamcast. */
    REG8(TMU_BASE + 4) = 0;
    REG16(0xffd00004) = 0;
    REG16(0xffd00008) = 0;
    REG16(0xffd0000c) = 0;
    REG32(0xa05f6910) = 0;
    REG32(0xa05f6914) = 0;
    REG32(0xa05f6918) = 0;
    REG32(0xa05f6920) = 0;
    REG32(0xa05f6924) = 0;
    REG32(0xa05f6928) = 0;
    REG32(0xa05f6930) = 0;
    REG32(0xa05f6934) = 0;
    REG32(0xa05f6938) = 0;
    dcCe3State[1] = 2;
    OEMWriteDebugString(L"DC CE3: OEMInit; 32 MiB emulator configuration\r\n");
    InitClock();
}

void InitClock(void)
{
    REG8(TMU_BASE + 4) = 0;
    REG16(TMU_BASE + 0x10) = 0x21; /* underflow interrupt, peripheral clock / 16 */
    REG32(TMU_BASE + 0x08) = TIMER_COUNTS_MS - 1;
    REG32(TMU_BASE + 0x0c) = TIMER_COUNTS_MS - 1;
    InterruptTable[16] = (DWORD)TimerISR;
    IntrPrio[16] = 1;
    REG16(0xffd00004) = 0x1000;
    REG8(TMU_BASE + 4) = 1;
    dcCe3State[1] = 3;
    OEMWriteDebugString(L"DC CE3: 1 ms timer enabled\r\n");
}

DWORD SC_GetTickCount(void) { return CurMSec; }
BOOL OEMInterruptEnable(DWORD id, LPVOID data, DWORD bytes)
{ (void)id; (void)data; (void)bytes; return FALSE; }
void OEMInterruptDisable(DWORD id) { (void)id; }
void OEMInterruptDone(DWORD id) { (void)id; }
BOOL OEMGetExtensionDRAM(LPDWORD start, LPDWORD length)
{ (void)start; (void)length; return FALSE; }

BOOL OEMGetRealTime(LPSYSTEMTIME time)
{
    DWORD seconds = (CurMSec - s_timeTick) / 1000;
    *time = s_time;
    seconds += time->wSecond + 60UL * time->wMinute + 3600UL * time->wHour;
    time->wSecond = (WORD)(seconds % 60);
    time->wMinute = (WORD)((seconds / 60) % 60);
    time->wHour = (WORD)((seconds / 3600) % 24);
    time->wMilliseconds = (WORD)((CurMSec - s_timeTick) % 1000);
    return TRUE;
}
BOOL OEMSetRealTime(LPSYSTEMTIME time)
{ s_time = *time; s_timeTick = CurMSec; return TRUE; }
BOOL OEMSetAlarmTime(LPSYSTEMTIME time) { (void)time; return FALSE; }
void OEMPowerOff(void) {}

BOOL OEMIoControl(DWORD code, LPVOID in, DWORD inBytes,
                  LPVOID out, DWORD outBytes, LPDWORD returned)
{
    (void)code; (void)in; (void)inBytes; (void)out; (void)outBytes;
    if (returned) *returned = 0;
    return FALSE;
}
