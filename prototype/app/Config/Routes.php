<?php

use CodeIgniter\Router\RouteCollection;

/** @var RouteCollection $routes */
// The longer path first, so that it is never taken for the lookup.
$routes->get('api/v1/registrations/all', 'Registrations::all');
$routes->get('api/v1/registrations', 'Registrations::index');
$routes->get('healthz', 'Registrations::health');
$routes->set404Override('App\Controllers\Registrations::notFound');
