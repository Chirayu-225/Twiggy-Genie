from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.errors import CommerceError
from app.routes import auth, cart, eval, orders, profile, restaurants

app = FastAPI(title="Twiggy Genie")
for module in (auth, profile, eval, restaurants, cart, orders):
    app.include_router(module.router, prefix="/api")


@app.exception_handler(RequestValidationError)
def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    # The default 422 body repeats the input, which can hold a password.
    detail = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


@app.exception_handler(CommerceError)
def commerce_error(request: Request, error: CommerceError) -> JSONResponse:
    return JSONResponse({"detail": error.to_dict()}, status_code=error.status_code)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
