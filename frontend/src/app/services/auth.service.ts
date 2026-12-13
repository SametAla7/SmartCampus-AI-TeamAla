import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { BehaviorSubject, Observable, catchError, finalize, of, shareReplay, switchMap, tap, throwError } from 'rxjs';

export interface User {
  id: string;
  nom: string;
  email: string;
  role: string;
  est_actif: boolean;
  date_creation: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  user: User;
}

@Injectable({ providedIn: 'root' })
export class AuthService {
  // Backend FastAPI (dev). Ajuster si le backend tourne sur un autre port/hôte.
  private apiUrl = 'http://127.0.0.1:8000/api';
  private tokenKey = 'access_token';
  private refreshTokenKey = 'refresh_token';
  private userSubject = new BehaviorSubject<User | null>(null);
  private refreshInFlight: Observable<TokenResponse> | null = null;
  user$ = this.userSubject.asObservable();

  constructor(private http: HttpClient) {}

  restoreSession(): Observable<TokenResponse | User | null> {
    if (['/oauth/callback', '/setup-profile'].includes(window.location.pathname)) {
      return of(null);
    }

    const refreshToken = localStorage.getItem(this.refreshTokenKey);
    if (refreshToken) {
      return this.refreshSession().pipe(
        catchError(() => {
          this.logout();
          return of(null);
        })
      );
    }

    if (!this.getToken()) return of(null);
    return this.me().pipe(
      tap(user => this.userSubject.next(user)),
      catchError(() => {
        this.logout();
        return of(null);
      })
    );
  }

  refreshSession(): Observable<TokenResponse> {
    if (this.refreshInFlight) return this.refreshInFlight;

    const refreshToken = localStorage.getItem(this.refreshTokenKey);
    if (!refreshToken) {
      return throwError(() => new Error('No refresh token available.'));
    }

    this.refreshInFlight = this.http.post<TokenResponse>(`${this.apiUrl}/auth/refresh`, { token: refreshToken }).pipe(
      tap(response => this.storeSession(response)),
      finalize(() => this.refreshInFlight = null),
      shareReplay(1)
    );
    return this.refreshInFlight;
  }

  login(email: string, mot_de_passe: string): Observable<TokenResponse> {
    return this.http.post<TokenResponse>(`${this.apiUrl}/auth/login`, { email, mot_de_passe }).pipe(
      tap(res => {
        this.storeSession(res);
      })
    );
  }

  register(nom: string, email: string, mot_de_passe: string): Observable<User> {
    return this.http.post<User>(`${this.apiUrl}/auth/register`, { nom, email, mot_de_passe, role: 'CANDIDAT' });
  }

  verifyEmail(token: string): Observable<{ message: string }> {
    return this.http.post<{ message: string }>(`${this.apiUrl}/auth/verify-email`, { token });
  }

  resendVerification(email: string): Observable<{ message: string }> {
    return this.http.post<{ message: string }>(`${this.apiUrl}/auth/resend-verification`, { email });
  }

  oauthProviders(): Observable<{ google: boolean; google_login_url: string }> {
    return this.http.get<{ google: boolean; google_login_url: string }>(`${this.apiUrl}/auth/oauth/providers`);
  }

  startGoogleLogin(loginUrl: string): void {
    window.location.href = loginUrl;
  }

  completeOAuth(accessToken: string, refreshToken: string, requiresPasswordSetup: boolean): Observable<User | null> {
    localStorage.setItem(this.tokenKey, accessToken);
    localStorage.setItem('refresh_token', refreshToken);
    this.userSubject.next(null);
    return requiresPasswordSetup ? of(null) : this.me();
  }

  setupPassword(mot_de_passe: string): Observable<User> {
    return this.http.post<{ message: string }>(`${this.apiUrl}/auth/setup-password`, { mot_de_passe }).pipe(
      switchMap(() => this.me())
    );
  }

  me(): Observable<User> {
    return this.http.get<User>(`${this.apiUrl}/auth/me`).pipe(
      tap(user => this.userSubject.next(user))
    );
  }

  forgotPassword(email: string): Observable<{ message: string }> {
    return this.http.post<{ message: string }>(`${this.apiUrl}/auth/forgot-password`, { email });
  }

  resetPassword(token: string, nouveau_mot_de_passe: string): Observable<{ message: string }> {
    return this.http.post<{ message: string }>(`${this.apiUrl}/auth/reset-password`, { token, nouveau_mot_de_passe });
  }

  // Page d'accueil selon le rôle de l'utilisateur
  homeRoute(role?: string | null): string {
    switch (role) {
      case 'ADMINISTRATEUR': return '/administration';
      case 'RESPONSABLE': return '/responsable';
      default: return '/conversations';
    }
  }

  logout() {
    localStorage.removeItem(this.tokenKey);
    localStorage.removeItem(this.refreshTokenKey);
    this.userSubject.next(null);
  }

  private storeSession(response: TokenResponse): void {
    localStorage.setItem(this.tokenKey, response.access_token);
    localStorage.setItem(this.refreshTokenKey, response.refresh_token);
    this.userSubject.next(response.user);
  }

  getToken(): string | null {
    return localStorage.getItem(this.tokenKey);
  }

  getUser(): User | null {
    return this.userSubject.value;
  }
}
