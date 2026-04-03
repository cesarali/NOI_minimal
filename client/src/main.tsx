import React from "react";
import ReactDOM from "react-dom/client";
import { RouterProvider, createBrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./app/App";
import GalleryView from "./features/gallery/GalleryView";
import ArtChatPage from "./features/artchat/ArtChatPage";
import LatentArtSpacesPage from "./features/latentartspaces/LatentArtSpacesPage";
import NetworksPage from "./features/networks/NetworksPage";
import "./app/theme.css";

const router = createBrowserRouter([
  { path: "/", element: <App />, children: [
    { index: true, element: <GalleryView /> },
    { path: "gallery-view", element: <GalleryView /> },
    { path: "artchat", element: <ArtChatPage /> },
    { path: "latent-art-spaces", element: <LatentArtSpacesPage /> },
    { path: "networks", element: <NetworksPage /> }
  ]}
]);

const qc = new QueryClient();
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={qc}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </React.StrictMode>
);
