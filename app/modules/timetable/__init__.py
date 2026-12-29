def __getattr__(name: str):
    if name == "router":
        from fastapi import APIRouter
        from app.modules.timetable.router import router as timetable_router
        from app.modules.timetable.substitutions_router import router as substitutions_router

        r = APIRouter()
        r.include_router(timetable_router)
        r.include_router(substitutions_router)
        return r
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
