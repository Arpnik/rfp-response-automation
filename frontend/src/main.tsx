import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import './index.css';
import { LiveProvider } from './lib/live';
import { PanelProvider } from './lib/panel';
import { ReviewerProvider } from './lib/reviewer';

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 5000 } },
});

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <ReviewerProvider>
          <PanelProvider>
            <LiveProvider>
              <App />
            </LiveProvider>
          </PanelProvider>
        </ReviewerProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
