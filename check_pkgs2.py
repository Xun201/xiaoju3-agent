try:
    import pystray
    print("SYSTEM pystray ok", getattr(pystray, "__version__", "?"))
except Exception as e:
    print("SYSTEM pystray MISSING:", repr(e))

try:
    import PIL
    print("SYSTEM PIL ok", getattr(PIL, "__version__", "?"))
except Exception as e:
    print("SYSTEM PIL MISSING:", repr(e))
