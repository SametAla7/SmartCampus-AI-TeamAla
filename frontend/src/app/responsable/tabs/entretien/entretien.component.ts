import { CommonModule } from '@angular/common';
import { Component, DestroyRef, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { forkJoin, interval } from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { AuthService } from '../../../services/auth.service';

interface Parcours {
  id: string;
  nom: string;
  etablissement: string;
}

interface Candidature {
  id: string;
  candidat_id: string;
  parcours: Parcours;
  statut: string;
}

interface CandidatureListResponse {
  items: Candidature[];
  total: number;
  page: number;
  limit: number;
}

interface Entretien {
  id: string;
  candidature_id: string;
  date: string;
  approuve: boolean;
}

interface QcmResult {
  score: number | null;
  date: string | null;
}

interface ComplementRequest {
  id: string;
  contenu: string;
  statut: string;
  date_demande: string;
  type_document?: string | null;
}

interface DocumentRecord {
  id: string;
  candidature_id: string;
  nom: string;
  type: string;
  taille_octets: number | null;
  date_ajout: string;
}

@Component({
  selector: 'app-responsable-entretien-tab',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './entretien.component.html',
  styleUrls: ['./entretien.component.css']
})
export class ResponsableEntretienTabComponent implements OnInit {
  private http = inject(HttpClient);
  private auth = inject(AuthService);
  private router = inject(Router);
  private destroyRef = inject(DestroyRef);
  private apiUrl = '/api';

  entretiens: Entretien[] = [];
  candidatures: Candidature[] = [];
  selected: Entretien | null = null;
  candidature: Candidature | null = null;
  qcm: QcmResult | null = null;
  complements: ComplementRequest[] = [];
  documents: DocumentRecord[] = [];
  documentsLoading = false;
  documentsError = '';
  loading = true;
  detailsLoading = false;
  saving = false;
  error = '';
  actionError = '';
  newDate = '';
  complement = '';

  get userName(): string {
    return this.auth.getUser()?.nom || 'Responsable';
  }

  get initials(): string {
    return this.userName.split(/\s+/).map(part => part[0]).join('').slice(0, 2).toUpperCase();
  }

  get pendingCount(): number {
    return this.candidatures.length;
  }

  get entretienByCandidature(): Map<string, Entretien> {
    return new Map(this.entretiens.map(entretien => [entretien.candidature_id, entretien]));
  }

  goTo(sectionId: string): void {
    document.getElementById(sectionId)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  ngOnInit(): void {
    interval(10000).pipe(takeUntilDestroyed(this.destroyRef)).subscribe(() => {
      if (this.candidature && !this.loading) this.loadComplements(this.candidature.id);
    });

    forkJoin({
      entretiens: this.http.get<Entretien[]>(`${this.apiUrl}/entretiens`),
      candidatures: this.http.get<CandidatureListResponse>(`${this.apiUrl}/candidatures?limit=100`)
    }).subscribe({
      next: ({ entretiens, candidatures }) => {
        this.entretiens = entretiens;
        this.candidatures = candidatures.items;
        this.loading = false;
        const firstCandidature = this.candidatures[0] ?? null;
        if (firstCandidature) this.selectCandidature(firstCandidature);
      },
      error: err => {
        this.loading = false;
        this.error = err.error?.detail ?? 'Impossible de charger les entretiens.';
      }
    });
  }

  selectCandidature(candidature: Candidature): void {
    const entretien = this.entretiens.find(item => item.candidature_id === candidature.id) ?? null;
    this.selected = entretien;
    this.newDate = entretien ? this.toLocalDateTime(entretien.date) : '';
    this.loadDetails(candidature);
  }

  approve(): void {
    if (!this.selected || this.selected.approuve || this.saving) return;
    this.saving = true;
    this.actionError = '';
    this.http.patch<Entretien>(`${this.apiUrl}/entretiens/${this.selected.id}/approval`, { approuve: true }).subscribe({
      next: updated => {
        this.selected = updated;
        this.entretiens = this.entretiens.map(item => item.id === updated.id ? updated : item);
        this.saving = false;
      },
      error: err => {
        this.saving = false;
        this.actionError = err.error?.detail ?? 'L’approbation n’a pas pu être enregistrée.';
      }
    });
  }

  schedule(): void {
    if (!this.candidature || !this.newDate || this.saving) return;
    this.saving = true;
    this.actionError = '';
    const date = new Date(this.newDate).toISOString();
    const saveRequest = this.selected
      ? this.http.patch<Entretien>(`${this.apiUrl}/entretiens/${this.selected.id}/reschedule`, { date })
      : this.http.post<Entretien>(`${this.apiUrl}/candidatures/${this.candidature.id}/entretiens`, { date });
    saveRequest.subscribe({
      next: entretien => {
        this.entretiens = [entretien, ...this.entretiens.filter(item => item.id !== entretien.id && item.candidature_id !== entretien.candidature_id)];
        this.selected = entretien;
        this.saving = false;
        this.newDate = this.toLocalDateTime(entretien.date);
        if (this.candidature) this.loadComplements(this.candidature.id);
      },
      error: err => {
        this.saving = false;
        this.actionError = err.error?.detail ?? 'Le rendez-vous n’a pas pu être planifié.';
      }
    });
  }

  requestComplement(): void {
    if (!this.candidature || !this.complement.trim() || this.saving) return;
    this.saving = true;
    this.actionError = '';
    this.http.post<ComplementRequest>(`${this.apiUrl}/candidatures/${this.candidature.id}/demandes-complement`, {
      contenu: this.complement.trim(),
      informations_attendues: this.complement.trim()
    }).subscribe({
      next: request => {
        this.complements = [request, ...this.complements];
        this.complement = '';
        this.saving = false;
      },
      error: err => {
        this.saving = false;
        this.actionError = err.error?.detail ?? 'La demande de complément n’a pas pu être envoyée.';
      }
    });
  }

  downloadDocument(document: DocumentRecord): void {
    this.http.get(`${this.apiUrl}/documents/${document.id}/download`, { responseType: 'blob' }).subscribe({
      next: content => {
        const url = URL.createObjectURL(content);
        const link = window.document.createElement('a');
        link.href = url;
        link.download = document.nom;
        link.click();
        URL.revokeObjectURL(url);
      },
      error: err => {
        this.documentsError = err.error?.detail ?? 'Impossible de télécharger ce document.';
      }
    });
  }

  logout(): void {
    this.auth.logout();
    this.router.navigate(['/login']);
  }

  private loadDetails(candidature: Candidature): void {
    this.detailsLoading = true;
    this.actionError = '';
    this.qcm = null;
    this.complements = [];
    this.documents = [];
    this.documentsError = '';
    this.candidature = candidature;
    this.loadQcm(candidature.id);
    this.loadComplements(candidature.id);
    this.loadDocuments(candidature.id);
  }

  private loadQcm(candidatureId: string): void {
    this.http.get<QcmResult | null>(`${this.apiUrl}/candidatures/${candidatureId}/qcm/result`).subscribe({
      next: result => { this.qcm = result; this.detailsLoading = false; },
      error: err => {
        this.actionError = err.error?.detail ?? 'Impossible de charger le résultat du QCM.';
        this.detailsLoading = false;
      }
    });
  }

  private toLocalDateTime(value: string): string {
    const date = new Date(value);
    const localDate = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
    return localDate.toISOString().slice(0, 16);
  }

  private loadComplements(candidatureId: string): void {
    this.http.get<ComplementRequest[]>(`${this.apiUrl}/candidatures/${candidatureId}/demandes-complement`).subscribe({
      next: requests => this.complements = requests,
      error: () => undefined
    });
  }

  private loadDocuments(candidatureId: string): void {
    this.documentsLoading = true;
    this.http.get<DocumentRecord[]>(`${this.apiUrl}/candidatures/${candidatureId}/documents`).subscribe({
      next: documents => {
        this.documents = documents;
        this.documentsLoading = false;
      },
      error: err => {
        this.documentsError = err.error?.detail ?? 'Impossible de charger les documents du candidat.';
        this.documentsLoading = false;
      }
    });
  }
}


