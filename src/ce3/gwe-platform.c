/* The emulated Dreamcast uses mains power and has no notification LEDs. */
#include <windows.h>
#include <battery.h>
#include <nled.h>
#include <led_drvr.h>

BOOL WINAPI BatteryDrvrGetStatus(PSYSTEM_POWER_STATUS_EX2 status, PBOOL changed)
{
    memset(status, 0, sizeof(*status));
    status->ACLineStatus = AC_LINE_ONLINE;
    status->BatteryFlag = BATTERY_FLAG_NO_BATTERY;
    status->BatteryLifePercent = BATTERY_PERCENTAGE_UNKNOWN;
    status->BatteryLifeTime = BATTERY_LIFE_UNKNOWN;
    status->BatteryFullLifeTime = BATTERY_LIFE_UNKNOWN;
    status->BackupBatteryFlag = BATTERY_FLAG_NO_BATTERY;
    status->BackupBatteryLifePercent = BATTERY_PERCENTAGE_UNKNOWN;
    status->BackupBatteryLifeTime = BATTERY_LIFE_UNKNOWN;
    status->BackupBatteryFullLifeTime = BATTERY_LIFE_UNKNOWN;
    if (changed) *changed = FALSE;
    return TRUE;
}
BOOL WINAPI NLedDriverInitialize(void) { return TRUE; }
void WINAPI NLedDriverPowerDown(BOOL off) { (void)off; }
BOOL WINAPI NLedDriverGetDeviceInfo(INT id, PVOID output)
{
    if (id == NLED_COUNT_INFO_ID && output) {
        ((struct NLED_COUNT_INFO *)output)->cLeds = 0;
        return TRUE;
    }
    return FALSE;
}
BOOL WINAPI NLedDriverSetDevice(INT id, PVOID input)
{ (void)id; (void)input; return FALSE; }
