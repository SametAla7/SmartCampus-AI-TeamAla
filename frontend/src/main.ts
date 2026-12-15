import 'zone.js';
import { bootstrapApplication } from '@angular/platform-browser';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { inject, provideAppInitializer } from '@angular/core';
import { provideRouter, Routes } from '@angular/router';
import { Component } from '@angular/core';
import { RouterOutlet } from '@angular/router';
import { authInterceptor } from './app/services/auth.interceptor';
import { AuthService } from './app/services/auth.service';

const routes: Routes = [
  { path: 'login', loadComponent: () => import('./app/login/login.component').then(m => m.LoginComponent) },
  { path: 'forgot-password', loadComponent: () => import('./app/forgot-password.component').then(m => m.ForgotPasswordComponent) },
  { path: 'reset-password', loadComponent: () => import('./app/reset-password.component').then(m => m.ResetPasswordComponent) },
  { path: 'oauth/callback', loadComponent: () => import('./app/oauth-callback.component').then(m => m.OAuthCallbackComponent) },
  { path: 'setup-profile', loadComponent: () => import('./app/setup-profile.component').then(m => m.SetupProfileComponent) },
  { path: 'dashboard', loadComponent: () => import('./app/dashboard/dashboard.component').then(m => m.DashboardComponent) },
  { path: 'conversations', loadComponent: () => import('./app/conversations/conversations.component').then(m => m.ConversationsComponent) },
  { path: 'orientation', loadComponent: () => import('./app/orientation/orientation.component').then(m => m.OrientationComponent) },
  { path: 'preinscription', loadComponent: () => import('./app/preinscription/preinscription.component').then(m => m.PreinscriptionComponent) },
  { path: 'qcm', loadComponent: () => import('./app/qcm/qcm.component').then(m => m.QcmComponent) },
  { path: 'dossier', loadComponent: () => import('./app/dossier/dossier.component').then(m => m.DossierComponent) },
  { path: 'responsable', loadComponent: () => import('./app/responsable/responsable.component').then(m => m.ResponsableComponent) },
  { path: 'documents', loadComponent: () => import('./app/documents/document-management.component').then(m => m.DocumentManagementComponent) },
  { path: '', redirectTo: 'login', pathMatch: 'full' },
  { path: '**', redirectTo: 'login' }
];

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterOutlet],
  template: '<router-outlet></router-outlet>'
})
export class AppComponent {}

bootstrapApplication(AppComponent, {
  providers: [
    provideHttpClient(withInterceptors([authInterceptor])),
    provideAppInitializer(() => inject(AuthService).restoreSession()),
    provideRouter(routes)
  ]
});
