/* zleak: DELIBERATELY BROKEN test drivers. For a throwaway test VM only. Never load one on a real PC.
 *
 * Each one asks to be told about every program that starts, then mishandles its claim on it. That is
 * the kind of bug that makes Windows keep every program that ever closed.
 *
 *   MODE 1  "reference": looks the program up (that takes a claim) and never gives the claim back.
 *   MODE 2  "reference + D2d": the same, and it also asks Windows for a drive letter name and never
 *           frees the answer. That is the fingerprint the real driver left behind.
 *   MODE 3  "handle": gives the claim back properly, but opens a kernel handle to the program and
 *           never closes it. Those handles live in Windows' own System process.
 *   MODE 4  "reference + own tag": never gives the claim back, and also leaves a small note of its
 *           own in kernel memory for each program, under its own 4 letter tag.
 *
 * And the DECOYS: correct drivers that do the same things and clean up after themselves. They are
 * loaded during the tests so the tool has innocent look-alikes to tell the guilty one from.
 *
 *   MODE 11  looks every new program up, and gives the claim back.
 *   MODE 12  the same, and asks for the drive letter name, and frees the answer.
 *   MODE 13  the same as 11, and makes a note under its own tag, and frees the note.
 *
 * Stopping a leaking driver stops NEW leaks. What already leaked stays until the VM restarts,
 * exactly like the real thing.
 */
#include <ntifs.h>

#ifndef ZLEAK_MODE
#define ZLEAK_MODE 1
#endif

#define WANT_VOLUME (ZLEAK_MODE == 2 || ZLEAK_MODE == 12)
#define TAG_LEAKER 0x346B4C5A   /* shows as "ZLk4" */
#define TAG_DECOY  0x37634459   /* shows as "YDc7" */

#if WANT_VOLUME
static PFILE_OBJECT VolumeFile = NULL;
static PDEVICE_OBJECT VolumeDevice = NULL;
#endif

static VOID NTAPI Notify(HANDLE ParentId, HANDLE ProcessId, BOOLEAN Create)
{
    PEPROCESS Process;
    UNREFERENCED_PARAMETER(ParentId);
    if (!Create)
        return;
    if (!NT_SUCCESS(PsLookupProcessByProcessId(ProcessId, &Process)))
        return;

#if ZLEAK_MODE == 3
    {
        HANDLE h;
        ObOpenObjectByPointer(Process, OBJ_KERNEL_HANDLE, NULL, 0x1000, *PsProcessType, KernelMode, &h);
        /* THE BUG: ZwClose(h) is missing. */
        ObDereferenceObject(Process);
    }
#elif ZLEAK_MODE == 1
    /* THE BUG: ObDereferenceObject(Process) is missing. */
#elif ZLEAK_MODE == 2
    /* THE BUG: ObDereferenceObject(Process) is missing. */
    if (VolumeDevice) {
        UNICODE_STRING Dos;
        IoVolumeDeviceToDosName(VolumeDevice, &Dos);
        /* THE SECOND BUG: ExFreePool(Dos.Buffer) is missing. */
    }
#elif ZLEAK_MODE == 4
    /* THE BUG: ObDereferenceObject(Process) is missing. */
    ExAllocatePoolWithTag((POOL_TYPE)512, 64, TAG_LEAKER);
    /* THE SECOND BUG: the note is never freed. */
#elif ZLEAK_MODE == 11
    ObDereferenceObject(Process);
#elif ZLEAK_MODE == 12
    if (VolumeDevice) {
        UNICODE_STRING Dos;
        if (NT_SUCCESS(IoVolumeDeviceToDosName(VolumeDevice, &Dos)))
            ExFreePool(Dos.Buffer);
    }
    ObDereferenceObject(Process);
#elif ZLEAK_MODE == 13
    {
        PVOID note = ExAllocatePoolWithTag((POOL_TYPE)512, 64, TAG_DECOY);
        if (note)
            ExFreePoolWithTag(note, TAG_DECOY);
    }
    ObDereferenceObject(Process);
#endif
}

static VOID NTAPI Unload(PDRIVER_OBJECT Driver)
{
    UNREFERENCED_PARAMETER(Driver);
    PsSetCreateProcessNotifyRoutine(Notify, TRUE);
#if WANT_VOLUME
    if (VolumeFile)
        ObDereferenceObject(VolumeFile);
#endif
}

NTSTATUS NTAPI DriverEntry(PDRIVER_OBJECT Driver, PUNICODE_STRING RegistryPath)
{
    UNREFERENCED_PARAMETER(RegistryPath);
    Driver->DriverUnload = Unload;
#if WANT_VOLUME
    {
        UNICODE_STRING Name = RTL_CONSTANT_STRING(L"\\DosDevices\\C:");
        PDEVICE_OBJECT Top;
        if (NT_SUCCESS(IoGetDeviceObjectPointer(&Name, FILE_READ_ATTRIBUTES, &VolumeFile, &Top)))
            VolumeDevice = VolumeFile->DeviceObject;
    }
#endif
    return PsSetCreateProcessNotifyRoutine(Notify, FALSE);
}
