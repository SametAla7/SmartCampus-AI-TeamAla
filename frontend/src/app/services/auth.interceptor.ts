import { HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, switchMap, throwError } from 'rxjs';
import { AuthService } from './auth.service';

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(AuthService);
  const token = auth.getToken();
  if (token) {
    req = req.clone({
      setHeaders: {
        Authorization: `Bearer ${token}`
      }
    });
  }

  return next(req).pipe(catchError(error => {
    const isAuthEndpoint = req.url.includes('/auth/login') || req.url.includes('/auth/refresh');
    if (error.status !== 401 || isAuthEndpoint || !req.headers.has('Authorization')) {
      return throwError(() => error);
    }

    return auth.refreshSession().pipe(
      switchMap(tokens => next(req.clone({
        setHeaders: { Authorization: `Bearer ${tokens.access_token}` }
      }))),
      catchError(refreshError => {
        auth.logout();
        return throwError(() => refreshError);
      })
    );
  }));
};
