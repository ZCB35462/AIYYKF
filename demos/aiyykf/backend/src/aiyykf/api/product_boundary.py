"""Retired HTTP entry points stay closed in the product runtime."""
import secrets

from fastapi.responses import JSONResponse


def replacement_for(method, path):
    path=path.rstrip('/')
    if path in {'/api/assistant/ask','/api/knowledge/procedure'}:
        return '/api/knowledge/ask' if '/knowledge/' in path else '/api/analysis/ask'
    if path.startswith('/api/knowledge/documents/'):
        return '/api/admin/workspace/documents'
    if method in {'POST','PUT','PATCH','DELETE'}:
        if path.startswith('/api/admin/datasets/'):
            return '/api/admin/workspace/data'
        if path.startswith('/api/admin/config/'):
            return '/api/admin/workspace'
        if path.startswith('/api/admin/settings/retrieval') or path.startswith('/api/admin/settings/knowledge/') or path=='/api/admin/knowledge/reindex':
            return '/api/admin/workspace/embedding'
    return None


def install_product_boundary(app,store,settings):
    @app.middleware('http')
    async def product_boundary(request,call_next):
        if settings.legacy_engineering_http:
            return await call_next(request)
        replacement=replacement_for(request.method,request.url.path)
        if request.method=='PUT' and request.url.path.rstrip('/')=='/api/admin/settings':
            try:
                body=await request.json()
            except ValueError:
                body=None
            if isinstance(body,dict) and (body.get('embedding') is not None or
                    isinstance(body.get('purposes'),dict) and set(body['purposes'])-{'chat'}):
                replacement='/api/admin/workspace/embedding'
        if replacement is None:
            return await call_next(request)
        session=request.cookies.get('session')
        identity=store.identity_for_session(session)
        if identity is None:
            return JSONResponse({'error':{'code':'UNAUTHORIZED','message':'请重新登录'}},status_code=401)
        if request.method not in {'GET','HEAD'}:
            token=request.headers.get('x-csrf-token','')
            active=store.get_session(session)
            if not active or not token or not secrets.compare_digest(token,active.csrf_token):
                return JSONResponse({'error':{'code':'CSRF_FAILED','message':'会话校验失败，请刷新后重试'}},status_code=403)
        return JSONResponse({'error':{'code':'ENTRY_RETIRED','message':'此入口已停用，请使用当前工作台任务流程','replacement':replacement}},status_code=410)
