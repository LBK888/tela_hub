"""Move a single verified local output to the OS trash. Never fall back to unlink."""
import os
import sys
import uuid
import ctypes as ct


def recycle(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError('Expected a regular file')
    if sys.platform != 'win32' or sys.getwindowsversion().major < 10:
        raise OSError('Requires a Windows Recycle Bin')
    if str(path).startswith('\\\\') or ct.windll.kernel32.GetDriveTypeW(path.anchor)!=3:
        raise OSError('Recycle Bin requires a local fixed drive')
    _windows(str(path.absolute()))
    if path.exists():
        raise OSError('Windows did not recycle the file')


def _windows(name):
    # Use an STA on the request thread. IFileOperation may otherwise ask to
    # delete permanently for a volume without trash or an oversized file.
    P, U, HR = ct.c_void_p, ct.c_uint, ct.c_long
    guid=lambda s: uuid.UUID(s).bytes_le
    sink_id=guid('04b0f1a7-9490-44bc-96e1-4296a31252e2')
    unknown=guid('00000000-0000-0000-c000-000000000046')
    refs=1
    recycled=False
    delete_result=None

    def query(this,iid,out):
        if ct.string_at(iid,16) not in (unknown,sink_id):
            out[0]=None
            return -2147467262
        out[0]=this
        add(this)
        return 0

    def add(this):
        nonlocal refs
        refs+=1
        return refs

    def release(this):
        nonlocal refs
        refs-=1
        return refs

    def before(this,flags,item):
        # Require TSF_DELETE_RECYCLE_IF_POSSIBLE in PreDeleteItem, including
        # on any subsequent attempt by the shell to use permanent deletion.
        return 0 if flags & 0x80 else -2147467260  # E_ABORT

    def after(this,flags,item,result,dest):
        nonlocal recycled,delete_result
        delete_result=result
        recycled=result>=0 and bool(dest)
        return 0

    # IFileOperationProgressSink vtable. Keep callbacks alive through Release.
    callbacks=[]
    def slot(args=(),fn=lambda *_:0):
        callbacks.append(ct.WINFUNCTYPE(HR,P,*args)(fn))
    slot((P,ct.POINTER(P)),query)
    slot((),add)
    slot((),release)
    slot()
    slot((HR,))
    slot((U,P,P))
    slot((U,P,P,HR,P))
    for _ in range(2):
        slot((U,P,P,P))
        slot((U,P,P,P,HR,P))
    slot((U,P),before)
    slot((U,P,HR,P),after)
    slot((U,P,P))
    slot((U,P,P,P,U,HR,P))
    slot((U,U))
    for _ in range(3):
        slot()
    table=(P*len(callbacks))(*(ct.cast(fn,P) for fn in callbacks))
    sink=ct.pointer(ct.pointer(table))

    def check(result):
        if result<0:
            raise OSError(f'Windows Recycle Bin refused the operation (0x{result&0xffffffff:08X})')

    def invoke(obj,index,*types):
        address=ct.cast(obj,ct.POINTER(ct.POINTER(P)))[0][index]
        return ct.WINFUNCTYPE(HR,P,*types)(address)

    ole=ct.windll.ole32
    op,item=P(),P()
    check(ole.CoInitializeEx(None,2))
    try:
        check(ole.CoCreateInstance(guid('3ad05575-8857-4850-9277-11b85bdb8e09'),None,1,
                                   guid('947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8'),ct.byref(op)))
        check(ct.windll.shell32.SHCreateItemFromParsingName(name,None,
              guid('43826d1e-e718-42ee-bc55-a1e261c37bfe'),ct.byref(item)))
        # FOFX_RECYCLEONDELETE, ALLOWUNDO, SILENT, NOCONFIRMATION, NOERRORUI
        check(invoke(op,5,U)(op,0x80000|0x40|4|0x10|0x400))
        check(invoke(op,18,P,P)(op,item,sink))
        performed=invoke(op,21)(op)
        if delete_result is not None:
            if delete_result & 0xffffffff in (0x80270027,0x80070020):
                raise OSError('檔案使用中，請關閉其他播放器後重試。 File in use. Close other players and retry.')
            check(delete_result)
        check(performed)
        aborted=ct.c_int()
        check(invoke(op,22,P)(op,ct.byref(aborted)))
        if aborted.value or not recycled:
            raise OSError('Windows did not confirm the Recycle Bin destination')
    finally:
        for obj in (item,op):
            if obj:
                invoke(obj,2)(obj)
        ole.CoUninitialize()
