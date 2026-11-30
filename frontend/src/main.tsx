import React from 'react'
import ReactDOM from 'react-dom/client'
import { RouterProvider } from 'react-router-dom'
import { QueryClient, QueryClientProvider, QueryCache } from '@tanstack/react-query'
import { MarketProvider } from './lib/market'
import { initializeFrontendExtensions } from './extensions/bootstrap'
import './index.css'

// 全局认证拦截: 任何 query/mutation 收到 401 (未登录/会话过期) → 跳登录页。
// api.ts 的 request() 已对 401 静默 (不弹 toast), 这里统一负责跳转。
// 排除 /login 自身的请求, 避免登录页请求失败又跳登录形成死循环。
// 仅识别真实认证错误 (未登录/会话过期/未初始化), 避免错误信息里恰好包含
// 股票代码等数字 (如 600401.SH 含 "401") 触发误登出。
const _isAuthRedirectError = (err: unknown): boolean => {
  if (!(err instanceof Error)) return false
  const msg = err.message || ''
  return (
    msg.includes('未登录')
    || msg.includes('会话已过期')
    || msg.includes('尚未初始化访问密码')
    || msg.includes('NOT_INITIALIZED')
  )
}

const _redirectToLogin = (() => {
  let redirecting = false
  return (err: unknown) => {
    if (redirecting) return
    if (!_isAuthRedirectError(err)) return
    // 已在登录页则不跳(避免死循环)
    if (window.location.pathname === '/login') return
    redirecting = true
    const redirect = encodeURIComponent(window.location.pathname + window.location.search)
    window.location.href = `/login?redirect=${redirect}`
  }
})()

const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (err) => _redirectToLogin(err),
  }),
  defaultOptions: {
    queries: {
      staleTime: 5_000,           // 5s 内复用,与 §4.2 Repository 不变量一致
      refetchOnWindowFocus: false,
    },
    mutations: {
      onError: (err) => _redirectToLogin(err),
    },
  },
})

async function bootstrap() {
  await initializeFrontendExtensions()
  const { router } = await import('./router')
  ReactDOM.createRoot(document.getElementById('root')!).render(
    <React.StrictMode>
      <QueryClientProvider client={queryClient}>
        <MarketProvider>
          <RouterProvider router={router} />
        </MarketProvider>
      </QueryClientProvider>
    </React.StrictMode>,
  )
}

void bootstrap()
