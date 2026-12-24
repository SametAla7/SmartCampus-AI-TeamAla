import { CommonModule } from '@angular/common';
import { Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { AuthService } from '../services/auth.service';

interface Parcours {
  id: string;
  nom: string;
  description: string | null;
  etablissement: 'IIT' | 'ISB';
}

interface Candidature {
  id: string;
  statut: string;
  parcours: Parcours;
  telephone?: string | null;
  serie_bac?: string | null;
  moyenne_generale?: string | null;
  consentement_donnees?: boolean;
  consentement_contact?: boolean;
}

interface Entretien {
  id: string;
  candidature_id: string;
  date: string;
  approuve: boolean;
}

@Component({
  selector: 'app-preinscription',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './preinscription.component.html',
  styleUrls: ['./preinscription.component.css']
})
export class PreinscriptionComponent implements OnInit {
  private http = inject(HttpClient);
  private auth = inject(AuthService);
  private router = inject(Router);
  private apiUrl = '/api';

  parcours: Parcours[] = [];
  selectedParcoursId = '';
  candidature: Candidature | null = null;
  entretien: Entretien | null = null;
  loading = true;
  submitting = false;
  booking = false;
  error = '';
  success = '';
  rdvError = '';
  rdvSuccess = '';

  firstName = '';
  lastName = '';
  email = '';
  phone = '';
  serieBac = 'Mathématiques';
  moyenne = '';
  consentData = false;
  consentContact = false;
  rdvDate = '';

  ngOnInit(): void {
    const user = this.auth.getUser();
    const parts = (user?.nom || '').trim().split(/\s+/);
    this.firstName = parts[0] || '';
    this.lastName = parts.slice(1).join(' ');
    this.email = user?.email || '';

    this.http.get<{ items: Parcours[] }>(`${this.apiUrl}/parcours`).subscribe({
      next: response => {
        this.parcours = response.items;
        this.selectedParcoursId = this.parcours[0]?.id || '';
        this.loading = false;
        this.loadExistingCandidature();
      },
      error: err => {
        this.error = err.error?.detail ?? 'Impossible de charger les formations.';
        this.loading = false;
      }
    });
  }

  submit(): void {
    if (!this.selectedParcoursId) {
      this.error = 'Selectionnez une formation avant de valider.';
      return;
    }
    if (!this.consentData || !this.consentContact) {
      this.error = 'Les consentements sont requis pour continuer.';
      return;
    }

    this.submitting = true;
    this.error = '';
    this.success = '';
    this.http.post<Candidature>(`${this.apiUrl}/candidatures`, {
      parcours_id: this.selectedParcoursId,
      telephone: this.phone || null,
      serie_bac: this.serieBac || null,
      moyenne_generale: this.moyenne || null,
      consentement_donnees: this.consentData,
      consentement_contact: this.consentContact
    }).subscribe({
      next: candidature => {
        this.candidature = candidature;
        this.success = 'Votre preinscription a ete enregistree.';
        this.submitting = false;
      },
      error: err => {
        this.error = err.error?.detail ?? "La preinscription n'a pas pu etre enregistree.";
        this.submitting = false;
      }
    });
  }

  bookInterview(): void {
    if (!this.candidature || !this.rdvDate || this.booking) return;
    this.booking = true;
    this.rdvError = '';
    this.rdvSuccess = '';
    this.http.post<Entretien>(`${this.apiUrl}/candidatures/${this.candidature.id}/entretiens`, {
      date: new Date(this.rdvDate).toISOString()
    }).subscribe({
      next: entretien => {
        this.entretien = entretien;
        this.rdvSuccess = 'Votre rendez-vous a ete reserve.';
        this.booking = false;
      },
      error: err => {
        this.rdvError = err.error?.detail ?? "Le rendez-vous n'a pas pu etre reserve.";
        this.booking = false;
      }
    });
  }

  backToConversation(): void { this.router.navigate(['/conversations']); }
  backToOrientation(): void { this.router.navigate(['/orientation']); }
  openQcm(): void { this.router.navigate(['/qcm']); }
  openDossier(): void { this.router.navigate(['/dossier']); }
  openEquivalence(): void { this.router.navigate(['/equivalence']); }

  logout(): void { this.auth.logout(); this.router.navigate(['/login']); }

  get initials(): string {
    const name = this.auth.getUser()?.nom?.trim() || 'YB';
    return name.split(/\s+/).map(part => part[0]).join('').slice(0, 2).toUpperCase();
  }

  private loadExistingCandidature(): void {
    this.http.get<{ items: Candidature[] }>(`${this.apiUrl}/candidatures?limit=1`).subscribe({
      next: response => {
        this.candidature = response.items[0] || null;
        if (this.candidature) {
          this.selectedParcoursId = this.candidature.parcours.id;
          this.phone = this.candidature.telephone || '';
          this.serieBac = this.candidature.serie_bac || this.serieBac;
          this.moyenne = this.candidature.moyenne_generale || '';
          this.consentData = !!this.candidature.consentement_donnees;
          this.consentContact = !!this.candidature.consentement_contact;
          this.loadEntretien(this.candidature.id);
        }
      },
      error: () => undefined
    });
  }

  private loadEntretien(candidatureId: string): void {
    this.http.get<Entretien[]>(`${this.apiUrl}/entretiens`).subscribe({
      next: items => { this.entretien = items.find(e => e.candidature_id === candidatureId) ?? null; },
      error: () => undefined
    });
  }
}
